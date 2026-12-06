import Foundation
#if canImport(AppIntents) && !os(tvOS)
import AppIntents
#endif

/// Deterministic, strictly read-only summary text for Shortcuts / Siri.
/// Reads only local ledger data or a local read-only snapshot; never mutates
/// accounts, categories, or transactions and makes zero network calls.
enum RanchOSFinanceSummaryIntentFormatter {
    static let emptyMessage = "No Ranch Finance transactions or local snapshot are saved on this device yet."

    static func spokenSummary(
        from snapshot: RanchOSFinanceReportSnapshot,
        isReadOnlySnapshot: Bool
    ) -> String {
        let report = snapshot.summary
        var parts: [String] = []
        if isReadOnlySnapshot {
            parts.append("From your read-only snapshot:")
        }
        parts.append(report.statusLine + ".")
        parts.append(
            "Income \(RanchOSFinanceMoney.format(report.income)), "
            + "expenses \(RanchOSFinanceMoney.format(report.expenses)), "
            + "remaining \(RanchOSFinanceMoney.format(report.remaining))."
        )
        if let top = report.categories.first {
            parts.append(
                "Largest category is \(top.name) at \(RanchOSFinanceMoney.format(top.total)) (\(top.percent))."
            )
        }
        return parts.joined(separator: " ")
    }

    @MainActor
    static func spokenSummary(
        from store: RanchOSFinanceStore,
        localSnapshot: RanchOSFinanceReportSnapshot? = nil
    ) -> String {
        if let latest = store.reportMonths(account: .all).first {
            let snapshot = store.reportSnapshot(month: latest, account: .all)
            return spokenSummary(from: snapshot, isReadOnlySnapshot: false)
        }
        if let localSnapshot {
            return spokenSummary(from: localSnapshot, isReadOnlySnapshot: true)
        }
        return emptyMessage
    }
}

#if canImport(AppIntents) && !os(tvOS)
@available(macOS 15.0, iOS 18.0, *)
struct ShowRanchFinanceSummaryIntent: AppIntent {
    static let title: LocalizedStringResource = "Show Ranch Finance Summary"
    static let description = IntentDescription(
        "Reads this month's deterministic Ranch Finance summary from this device without changing any data."
    )
    static let openAppWhenRun: Bool = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresLocalDeviceAuthentication

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let message = await MainActor.run {
            let store = RanchOSFinanceStore.readOnly(
                from: RanchOSFinanceStore.defaultPersistenceURL())
            let fallback = RanchOSFinanceStore.loadLocalSnapshot(
                from: RanchOSFinanceStore.defaultSnapshotURL())
            return RanchOSFinanceSummaryIntentFormatter.spokenSummary(
                from: store, localSnapshot: fallback)
        }
        return .result(dialog: IntentDialog(stringLiteral: message))
    }
}

@available(macOS 15.0, iOS 18.0, *)
struct RanchOSFinanceShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: ShowRanchFinanceSummaryIntent(),
            phrases: [
                "Show this month's Ranch Finance summary in \(.applicationName)",
                "Read Ranch Finance summary in \(.applicationName)",
            ],
            shortTitle: "Ranch Finance Summary",
            systemImageName: "chart.bar.doc.horizontal"
        )
    }
}
#endif
