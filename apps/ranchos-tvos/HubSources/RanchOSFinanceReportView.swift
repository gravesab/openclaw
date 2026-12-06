import Charts
import SwiftUI
import UniformTypeIdentifiers
#if os(iOS)
import UIKit
#endif

/// Finance's Reports page: one month for one account, as the summary cards
/// read it. The iPhone and Apple TV open this summary. The Mac and iPad keep
/// the full Finance screens.

/// Monthly expense report for the iPhone and Apple TV. Accounts, categories,
/// and statements stay on the Mac and iPad.
struct RanchOSFinancePhoneSummary: View {
    @State private var store = RanchOSFinanceStore()

    var body: some View {
#if os(iOS)
        summary
            .navigationBarTitleDisplayMode(.inline)
            .safeAreaInset(edge: .top, spacing: 0) { summaryBanner }
#elseif os(tvOS)
        summary
            .safeAreaInset(edge: .top, spacing: 0) { summaryBanner }
#else
        summary
#endif
    }

    private var summary: some View {
        RanchOSFinanceReportsPage(store: store)
            .navigationTitle("Finance")
            .background(.background)
    }

    private var summaryBanner: some View {
        Text("Monthly summary on this iPhone. Accounts, categories, and statements are added on the Mac and iPad.")
            .font(.footnote)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 20)
            .padding(.vertical, 10)
            .background {
#if os(tvOS)
                Rectangle().fill(.regularMaterial)
#else
                Rectangle().fill(.bar)
#endif
            }
    }
}
struct RanchOSFinanceReportsPage: View {
    let store: RanchOSFinanceStore

    @Environment(\.scenePhase) private var scenePhase
    @State private var account = RanchOSFinanceChartAccountFilter.all
    @State private var monthID: String?
    @State private var openCategoryIDs: Set<UUID> = []
    @State private var exporting = false
    @State private var exportMessage: String?
    @State private var exportingSnapshot = false
    @State private var importingSnapshot = false
    @State private var importedSnapshot: RanchOSFinanceReportSnapshot?
    @State private var importedSnapshotName: String?
    @State private var snapshotMessage: String?
#if !os(tvOS)
    @State private var highlightText: String?
#endif
    @Environment(\.horizontalSizeClass) private var reportWidth

    /// Menu pickers fit a touch screen. The Mac keeps its popup picker.
    private var usesMenuPickers: Bool {
#if os(iOS)
        true
#else
        false
#endif
    }

    /// Compact width stacks each line. Regular width, including iPad and Mac, uses columns.
    private var usesStackedSummary: Bool {
#if os(iOS)
        reportWidth == .compact
#else
        false
#endif
    }

    private var months: [RanchOSFinanceReadyMonth] { store.reportMonths(account: account) }

    private var selectedMonth: RanchOSFinanceReadyMonth? {
        months.first(where: { $0.id == monthID }) ?? months.first
    }

    var body: some View {
        let activeSnapshot: RanchOSFinanceReportSnapshot? = importedSnapshot
            ?? selectedMonth.map { store.reportSnapshot(month: $0, account: account) }
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                if importedSnapshot != nil {
                    importedSnapshotBanner
                } else {
                    filters
                }
                if let snapshotMessage {
                    Text(snapshotMessage)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if let snapshot = activeSnapshot {
                    let report = snapshot.summary
                    let loans = snapshot.loans
                    let costs = snapshot.costs
                    let trend = snapshot.trend
                    if usesStackedSummary {
                        summary(report)
#if !os(tvOS)
                        highlightCard
#endif
                        categoryChart(report)
                        categories(report)
                        trendChart(trend, monthLabel: report.month.label)
                        groups(report)
                        lastYear(report)
                        loansSection(loans)
                        costsSection(costs)
                    } else {
                        summary(report)
#if !os(tvOS)
                        highlightCard
#endif
                        LazyVGrid(
                            columns: [
                                GridItem(.flexible(), alignment: .top),
                                GridItem(.flexible(), alignment: .top),
                            ],
                            alignment: .leading,
                            spacing: 20
                        ) {
                            if !report.categories.isEmpty {
                                categoryChart(report)
                            }
                            trendChart(trend, monthLabel: report.month.label)
                            categories(report)
                            groups(report)
                            lastYear(report)
                            loansSection(loans)
                            costsSection(costs)
                        }
                    }
                    export(snapshot)
                } else {
                    VStack(alignment: .leading, spacing: 10) {
                        Text(store.ledger.charges.isEmpty
                            ? "No transactions yet. Reports appear after the first statement comes in, or open a read-only snapshot exported from a Mac or iPad."
                            : "No transactions for this account.")
                            .foregroundStyle(.secondary)
#if !os(tvOS)
                        Button("Open snapshot JSON") {
                            snapshotMessage = nil
                            importingSnapshot = true
                        }
                        .buttonStyle(.bordered)
#endif
                    }
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .onAppear { store.reloadFromDisk() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { store.reloadFromDisk() }
        }
#if !os(tvOS)
        .task(id: activeSnapshot) {
            highlightText = nil
            guard let snapshot = activeSnapshot else { return }
            let generated = await RanchOSFinanceLiveReportHighlighter().highlight(for: snapshot)
            if !Task.isCancelled {
                highlightText = generated
            }
        }
        .fileImporter(
            isPresented: $importingSnapshot,
            allowedContentTypes: [.json],
            allowsMultipleSelection: false
        ) { result in
            handleSnapshotImport(result)
        }
#endif
    }

#if !os(tvOS)
    @ViewBuilder
    private var highlightCard: some View {
        if let highlightText {
            RanchOSFinanceChartBox("On-device highlight") {
                VStack(alignment: .leading, spacing: 6) {
                    Text(highlightText)
                        .font(.subheadline)
                        .fixedSize(horizontal: false, vertical: true)
                    Text("Generated on device from the report totals above. The figures in the cards are the report.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
#endif

    private var importedSnapshotBanner: some View {
        RanchOSFinanceChartBox("Read-only snapshot") {
            VStack(alignment: .leading, spacing: 8) {
                Label(
                    importedSnapshotName.map { "Viewing read-only snapshot · \($0)" }
                        ?? "Viewing read-only snapshot",
                    systemImage: "lock.doc")
                    .font(.subheadline.weight(.medium))
                Text("This snapshot is read only and does not modify the local ledger on this device.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                HStack(spacing: 12) {
                    Button("Close snapshot") {
                        importedSnapshot = nil
                        importedSnapshotName = nil
                        openCategoryIDs = []
                        snapshotMessage = nil
                    }
                    .buttonStyle(.bordered)
#if !os(tvOS)
                    Button("Open another snapshot") {
                        snapshotMessage = nil
                        importingSnapshot = true
                    }
                    .buttonStyle(.bordered)
#endif
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var filters: some View {
        RanchOSFinanceChartBox("Report") {
            VStack(alignment: .leading, spacing: 8) {
                Picker("Account", selection: $account) {
                    Text("All accounts").tag(RanchOSFinanceChartAccountFilter.all)
                    ForEach(store.accountsByName) { account in
                        Text(store.accountLabel(account)).tag(RanchOSFinanceChartAccountFilter.account(account.id))
                    }
                    if !store.chartMonths(account: .unassigned).isEmpty {
                        Text("No account").tag(RanchOSFinanceChartAccountFilter.unassigned)
                    }
                }
                .ranchReportPicker(phone: usesMenuPickers)
                .onChange(of: account) { _, _ in
                    monthID = nil
                    openCategoryIDs = []
                    exportMessage = nil
                }
                if !months.isEmpty {
                    Picker("Month", selection: monthSelection) {
                        ForEach(months) { month in
                            Text(month.label).tag(month.id)
                        }
                    }
                    .ranchReportPicker(phone: usesMenuPickers)
                }
                Text("Opens on the latest month. Totals include every transaction kept for that month, through the newest one.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
#if !os(tvOS)
                Button("Open snapshot JSON") {
                    snapshotMessage = nil
                    importingSnapshot = true
                }
                .buttonStyle(.bordered)
                .font(.caption)
#endif
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var monthSelection: Binding<String> {
        Binding(
            get: { selectedMonth?.id ?? "" },
            set: { id in
                monthID = id
                openCategoryIDs = []
                exportMessage = nil
            })
    }

    private func summary(_ report: RanchOSFinanceSummaryReport) -> some View {
        RanchOSFinanceChartBox("Monthly summary") {
            VStack(alignment: .leading, spacing: 8) {
                Text("\(report.month.label) · \(report.accountLabel)")
                    .font(usesStackedSummary ? .subheadline.weight(.medium) : .headline)
                Text(report.throughLabel)
                    .font(.subheadline)
                Text("These totals match the transactions kept for this month.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                reportLine("Income", value: RanchOSFinanceMoney.format(report.income))
                reportLine("Expenses", value: RanchOSFinanceMoney.format(report.expenses))
                Divider()
                reportLine(
                    "Remaining",
                    value: RanchOSFinanceMoney.format(report.remaining),
                    emphasize: true,
                    tint: report.remaining < 0 ? Color.red : Color.primary)
                reportLine("Transactions", value: "\(report.transactionCount)")
                if report.duplicatesLeftOut > 0 {
                    reportLine("Duplicates left out", value: "\(report.duplicatesLeftOut)")
                }
                reportLine(
                    RanchOSFinanceSuggestionLabels.uncategorized,
                    value: RanchOSFinanceMoney.format(report.uncategorizedExpenses))
                if report.uncategorizedExpenses > 0 {
                    Text(usesStackedSummary
                        ? "These are assigned on the Mac or iPad."
                        : "Assign these on Recent transactions or the Categories page.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Text(RanchOSFinanceSummaryReport.treatment)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func categories(_ report: RanchOSFinanceSummaryReport) -> some View {
        RanchOSFinanceChartBox("Expenses by category") {
            VStack(alignment: .leading, spacing: 8) {
                if report.categories.isEmpty {
                    Text("No expenses this month.")
                        .foregroundStyle(.secondary)
                }
                ForEach(report.categories) { category in
                    Button {
                        if openCategoryIDs.contains(category.categoryID) {
                            openCategoryIDs.remove(category.categoryID)
                        } else {
                            openCategoryIDs.insert(category.categoryID)
                        }
                    } label: {
                        categoryLine(category)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint("Shows the vendors in this category")
                    if openCategoryIDs.contains(category.categoryID) {
                        ForEach(category.vendors) { vendor in
                            reportLine(vendor.name, value: RanchOSFinanceMoney.format(vendor.total))
                                .padding(.leading, 28)
                        }
                    }
                }
                if !report.categories.isEmpty {
                    Text(usesStackedSummary
                        ? "Largest first. Select a category to see its vendors."
                        : "Largest first. Click a category to see its vendors.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func groups(_ report: RanchOSFinanceSummaryReport) -> some View {
        RanchOSFinanceChartBox("Expenses by chart filter") {
            VStack(alignment: .leading, spacing: 8) {
                if report.groups.isEmpty {
                    Text(usesStackedSummary
                        ? "No chart filters yet. Filters are made on the Mac or iPad."
                        : "No chart filters yet. On Charts, use New filter to make groups such as Ranch or Household.")
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(report.groups) { group in
                        reportLine(group.name, value: RanchOSFinanceMoney.format(group.expenses))
                    }
                    reportLine("In no chart filter", value: RanchOSFinanceMoney.format(report.expensesOutsideGroups))
                        .foregroundStyle(.secondary)
                    Text(report.groupsOverlap
                        ? "Some categories are in more than one filter, so they count in each, and these lines add up to more than Expenses."
                        : "Each category is in at most one filter, so these lines add up to Expenses.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func lastYear(_ report: RanchOSFinanceSummaryReport) -> some View {
        let prior = report.lastYear
        return RanchOSFinanceChartBox("Same month last year") {
            VStack(alignment: .leading, spacing: 8) {
                Text("\(report.month.label) compared with \(prior.label)")
                    .font(usesStackedSummary ? .subheadline.weight(.medium) : .headline)
                compareRow("Income", now: report.income, then: prior.income)
                compareRow("Expenses", now: report.expenses, then: prior.expenses)
                if prior.categories.isEmpty {
                    Text("No expenses in either month.")
                        .foregroundStyle(.secondary)
                } else {
                    Divider()
                    ForEach(prior.categories) { row in
                        compareRow(row.name, now: row.total, then: row.priorTotal)
                            .font(.subheadline)
                    }
                }
                Text("Each line is this month, then last year.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func compareRow(_ name: String, now: Decimal, then: Decimal) -> some View {
        let figures = "\(RanchOSFinanceMoney.format(now)) · \(RanchOSFinanceMoney.format(then))"
        return Group {
            if usesStackedSummary {
                VStack(alignment: .leading, spacing: 2) {
                    Text(name)
                        .font(.subheadline)
                    Text(figures)
                        .font(.subheadline)
                        .monospacedDigit()
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack {
                    Text(name)
                    Spacer()
                    Text(figures)
                        .monospacedDigit()
                }
            }
        }
    }

    @ViewBuilder
    private func categoryLine(_ category: RanchOSFinanceReportCategory) -> some View {
        let figures = "\(RanchOSFinanceMoney.format(category.total)) · \(category.percent)"
        if usesStackedSummary {
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Image(systemName: openCategoryIDs.contains(category.categoryID)
                        ? "chevron.down" : "chevron.right")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Text(category.name)
                        .font(.subheadline.weight(.medium))
                        .lineLimit(2)
                }
                Text(figures)
                    .font(.subheadline)
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .padding(.leading, 20)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            HStack {
                Image(systemName: openCategoryIDs.contains(category.categoryID)
                    ? "chevron.down" : "chevron.right")
                    .foregroundStyle(.secondary)
                Text(category.name)
                Spacer()
                Text(figures)
                    .monospacedDigit()
            }
        }
    }

    @ViewBuilder
    private func reportLine(
        _ title: String, value: String, emphasize: Bool = false, tint: Color = .primary
    ) -> some View {
        if usesStackedSummary {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.subheadline)
                Text(value)
                    .font(.subheadline.weight(emphasize ? .semibold : .regular))
                    .monospacedDigit()
                    .foregroundStyle(tint)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, 2)
        } else if emphasize {
            LabeledContent(title) {
                Text(value)
                    .fontWeight(.semibold)
                    .foregroundStyle(tint)
            }
        } else {
            LabeledContent(title, value: value)
        }
    }

    @ViewBuilder
    private func categoryChart(_ report: RanchOSFinanceSummaryReport) -> some View {
        if report.categories.isEmpty {
            EmptyView()
        } else {
            RanchOSFinanceChartBox("Category chart") {
                VStack(alignment: .leading, spacing: 8) {
                    Chart(report.categories) { category in
                        BarMark(
                            x: .value("Expenses", chartDouble(category.total)),
                            y: .value("Category", category.name))
                            .foregroundStyle(Color.accentColor)
                    }
                    .frame(minHeight: usesStackedSummary ? 160 : 220)
                    .accessibilityLabel("Bar chart of expenses by category for \(report.month.label)")
                    Text("Bar lengths follow the category totals. The amounts in the list are the report.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    @ViewBuilder
    private func trendChart(_ trend: [RanchOSFinanceTrendMonth], monthLabel: String) -> some View {
        RanchOSFinanceChartBox("Income and expenses") {
            VStack(alignment: .leading, spacing: 8) {
                if trend.isEmpty {
                    Text("No months to chart yet.")
                        .foregroundStyle(.secondary)
                } else {
                    Chart(trendPoints(trend)) { point in
                        BarMark(
                            x: .value("Month", point.month),
                            y: .value("Amount", point.amount))
                            .foregroundStyle(by: .value("Series", point.series))
                            .position(by: .value("Series", point.series))
                    }
                    .frame(minHeight: usesStackedSummary ? 160 : 220)
                    .accessibilityLabel("Income and expenses by month, through \(monthLabel)")
                    Text("Each month uses the same income and expenses as its summary.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func loansSection(_ loans: [RanchOSFinanceLoanBalanceLine]) -> some View {
        RanchOSFinanceChartBox("Loan balances") {
            VStack(alignment: .leading, spacing: 8) {
                if loans.isEmpty {
                    Text(usesStackedSummary
                        ? "No loan payoff is saved for this account filter."
                        : "No loan payoff is saved for this account filter. A payoff is entered on Accounts.")
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(loans) { loan in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(loan.name)
                            .font(.subheadline.weight(.medium))
                        if let purpose = loan.purpose, !purpose.isEmpty {
                            Text(purpose)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        if let amount = loan.latestAmount, let date = loan.latestDate {
                            Text("Payoff \(RanchOSFinanceMoney.dollarsAndCents(amount)) as of \(RanchOSFinanceDates.display(date))")
                                .font(.subheadline)
                                .monospacedDigit()
                                .fixedSize(horizontal: false, vertical: true)
                        } else {
                            Text("No payoff saved.")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                        ForEach(Array(loan.history.enumerated()), id: \.offset) { _, point in
                            if let decline = point.declineToNewer {
                                Text(payoffDeclineLine(point: point, decline: decline))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                }
                Text("Payoff amounts are the dated snapshots already saved. A missing date is left blank.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func costsSection(_ costs: RanchOSFinanceCostReport) -> some View {
        RanchOSFinanceChartBox("Cost by thing") {
            VStack(alignment: .leading, spacing: 8) {
                if costs.targets.isEmpty {
                    Text("Nothing is linked to equipment, a property asset, an operation, or the household this month.")
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(costs.targets) { target in
                    reportLine(
                        "\(target.name) · \(target.kind.label)",
                        value: RanchOSFinanceMoney.format(target.total))
                }
                reportLine("Unallocated", value: RanchOSFinanceMoney.format(costs.unallocated))
                Text(RanchOSFinanceCostReport.scopeNote)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func payoffDeclineLine(point: RanchOSFinanceLoanPayoffPoint, decline: Decimal) -> String {
        let dated = "\(RanchOSFinanceDates.display(point.date)): \(RanchOSFinanceMoney.dollarsAndCents(point.amount))"
        if decline > 0 {
            return "\(dated), then down \(RanchOSFinanceMoney.dollarsAndCents(decline))"
        }
        if decline < 0 {
            return "\(dated), then up \(RanchOSFinanceMoney.dollarsAndCents(-decline))"
        }
        return "\(dated), then unchanged"
    }

    private func trendPoints(_ trend: [RanchOSFinanceTrendMonth]) -> [RanchOSFinanceTrendChartPoint] {
        trend.flatMap { month in
            [
                RanchOSFinanceTrendChartPoint(month: month.label, series: "Income", amount: chartDouble(month.income)),
                RanchOSFinanceTrendChartPoint(month: month.label, series: "Expenses", amount: chartDouble(month.expenses)),
            ]
        }
    }

    private func chartDouble(_ value: Decimal) -> Double {
        NSDecimalNumber(decimal: value).doubleValue
    }

    @ViewBuilder
    private func export(_ snapshot: RanchOSFinanceReportSnapshot) -> some View {
        let report = snapshot.summary
#if os(tvOS)
        RanchOSFinanceChartBox("Export") {
            Text("Export the CSV or snapshot from the Mac or iPad.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
#elseif !os(tvOS)
        RanchOSFinanceChartBox("Export") {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 12) {
                    Button("Export CSV") {
                        exportMessage = nil
                        exporting = true
                    }
                    .buttonStyle(.borderedProminent)
                    Button("Export snapshot JSON") {
                        exportMessage = nil
                        exportingSnapshot = true
                    }
                    .buttonStyle(.bordered)
                }
                ShareLink(item: RanchOSFinanceReportCSV.text(report)) {
                    Label("Share CSV", systemImage: "square.and.arrow.up")
                }
                Text("Writes this month's report as a CSV file (version 1 columns unchanged) or a read-only JSON snapshot for another Apple device without raw statements or credentials.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if let exportMessage {
                    Text(exportMessage)
                        .font(.caption)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fileExporter(
            isPresented: $exporting,
            document: RanchOSFinanceReportDocument(text: RanchOSFinanceReportCSV.text(report)),
            contentType: .commaSeparatedText,
            defaultFilename: RanchOSFinanceReportCSV.fileName(report)
        ) { result in
            switch result {
            case .success(let url):
                exportMessage = "Exported \(url.lastPathComponent)."
            case .failure(let error):
                exportMessage = "Export did not finish: \(error.localizedDescription)"
            }
        }
        .fileExporter(
            isPresented: $exportingSnapshot,
            document: RanchOSFinanceSnapshotDocument(data: (try? RanchOSFinanceReportSnapshot.jsonData(snapshot)) ?? Data()),
            contentType: .json,
            defaultFilename: RanchOSFinanceReportSnapshot.fileName(snapshot)
        ) { result in
            switch result {
            case .success(let url):
                exportMessage = "Exported snapshot \(url.lastPathComponent)."
            case .failure(let error):
                exportMessage = "Snapshot export did not finish: \(error.localizedDescription)"
            }
        }
#endif
    }

#if !os(tvOS)
    private func handleSnapshotImport(_ result: Result<[URL], Error>) {
        switch result {
        case .failure(let error):
            if error is CancellationError { return }
            if let cocoa = error as? CocoaError, cocoa.code == .userCancelled { return }
            snapshotMessage = "Snapshot could not be opened: \(error.localizedDescription)"
        case .success(let urls):
            guard let url = urls.first else { return }
            let accessed = url.startAccessingSecurityScopedResource()
            defer {
                if accessed { url.stopAccessingSecurityScopedResource() }
            }
            do {
                let loaded = try RanchOSFinanceReportSnapshot.load(from: url)
                importedSnapshot = loaded
                importedSnapshotName = url.lastPathComponent
                openCategoryIDs = []
                snapshotMessage = nil
            } catch {
                snapshotMessage = "Snapshot rejected: \(error.localizedDescription)"
            }
        }
    }
#endif
}

private struct RanchOSFinanceTrendChartPoint: Identifiable {
    var month: String
    var series: String
    var amount: Double
    var id: String { month + ":" + series }
}

private extension View {
    @ViewBuilder
    func ranchReportPicker(phone: Bool) -> some View {
        if phone {
            self.pickerStyle(.menu)
        } else {
            self
        }
    }
}

#if !os(tvOS)
struct RanchOSFinanceReportDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.commaSeparatedText] }

    var text: String

    init(text: String) {
        self.text = text
    }

    init(configuration: ReadConfiguration) throws {
        guard let data = configuration.file.regularFileContents else {
            throw CocoaError(.fileReadCorruptFile)
        }
        text = String(decoding: data, as: UTF8.self)
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: Data(text.utf8))
    }
}

struct RanchOSFinanceSnapshotDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.json] }

    var data: Data

    init(data: Data) {
        self.data = data
    }

    init(configuration: ReadConfiguration) throws {
        guard let bytes = configuration.file.regularFileContents else {
            throw CocoaError(.fileReadCorruptFile)
        }
        data = bytes
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}
#endif
