import Foundation
#if canImport(FoundationModels) && !os(tvOS)
import FoundationModels
#endif

/// Optional, strictly read-only on-device highlight for a Finance report snapshot.
/// Reads only the deterministic snapshot totals and top category names. Never
/// touches raw statements, account numbers, credentials, or external networks,
/// and never writes back into the ledger.
protocol RanchOSFinanceReportHighlighting: Sendable {
    func highlight(for snapshot: RanchOSFinanceReportSnapshot) async -> String?
}

#if canImport(FoundationModels) && !os(tvOS)
@available(macOS 26, iOS 26, *)
@Generable
struct RanchOSFinanceReportHighlightReply {
    @Guide(description: "One or two brief plain-English sentences summarizing only the provided totals and top categories, without inventing any numbers.")
    var summary: String
}
#endif

/// Deterministic prompt builder and strict output cleaner shared by the live
/// on-device highlighter and unit tests.
enum RanchOSFinanceReportHighlighter {
    static let maxCharacters = 280

    static let instructions =
        "Summarize the provided monthly finance snapshot in one or two short plain-English sentences. "
        + "Use only the exact month, totals, and category names given. "
        + "Never invent numbers, vendors, account details, or financial advice."

    static func prompt(for snapshot: RanchOSFinanceReportSnapshot) -> String {
        let report = snapshot.summary
        var lines: [String] = [
            "Month: \(report.month.label)",
            "Scope: \(report.accountLabel)",
            "Income: \(RanchOSFinanceMoney.format(report.income))",
            "Expenses: \(RanchOSFinanceMoney.format(report.expenses))",
            "Remaining: \(RanchOSFinanceMoney.format(report.remaining))",
        ]
        if report.uncategorizedExpenses > 0 {
            lines.append("Uncategorized expenses: \(RanchOSFinanceMoney.format(report.uncategorizedExpenses))")
        }
        let topCategories = report.categories.prefix(5).map { category in
            "\(String(category.name.prefix(40))) (\(RanchOSFinanceMoney.format(category.total)), \(category.percent))"
        }
        if !topCategories.isEmpty {
            lines.append("Top categories: \(topCategories.joined(separator: "; "))")
        }
        lines.append("Status: \(report.statusLine)")
        return lines.joined(separator: "\n")
    }

    /// Collapses whitespace/newlines, strips surrounding quotes, and fails
    /// closed to nil if empty, overlong, or containing control characters.
    static func clean(_ raw: String) -> String? {
        var text = raw
            .components(separatedBy: .whitespacesAndNewlines)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if text.count >= 2, text.hasPrefix("\""), text.hasSuffix("\"") {
            text = String(text.dropFirst().dropLast())
                .trimmingCharacters(in: .whitespacesAndNewlines)
        }
        guard !text.isEmpty, text.count <= maxCharacters else { return nil }
        guard text.unicodeScalars.allSatisfy({ !CharacterSet.controlCharacters.contains($0) }) else {
            return nil
        }
        return text
    }
}

/// On-device Apple Intelligence highlighter (macOS 26+ / iOS 26+ / iPadOS 26+).
/// Fails closed silently to nil on tvOS, older OSes, ineligible hardware, or
/// any model error so the deterministic report cards remain unaffected.
struct RanchOSFinanceLiveReportHighlighter: RanchOSFinanceReportHighlighting {
    func highlight(for snapshot: RanchOSFinanceReportSnapshot) async -> String? {
#if canImport(FoundationModels) && !os(tvOS)
        if #available(macOS 26, iOS 26, *) {
            guard snapshot.summary.transactionCount > 0 else { return nil }
            guard SystemLanguageModel.default.availability == .available else { return nil }
            do {
                let session = LanguageModelSession(instructions: RanchOSFinanceReportHighlighter.instructions)
                let prompt = RanchOSFinanceReportHighlighter.prompt(for: snapshot)
                let options = GenerationOptions(samplingMode: .greedy)
                let response = try await session.respond(
                    to: prompt,
                    generating: RanchOSFinanceReportHighlightReply.self,
                    options: options)
                return RanchOSFinanceReportHighlighter.clean(response.content.summary)
            } catch {
                return nil
            }
        }
#endif
        return nil
    }
}
