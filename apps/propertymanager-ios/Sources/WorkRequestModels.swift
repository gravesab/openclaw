import Foundation

struct WorkRequestMaterial: Identifiable, Codable, Hashable {
    let id = UUID()
    var name = ""
    var quantity = ""
    var unit = ""
    var note = ""

    static func manualEntry() -> WorkRequestMaterial {
        var material = WorkRequestMaterial()
        material.quantity = "1"
        return material
    }
}

struct WorkRequestSubmission: Codable {
    let description: String
    let area: String?
    let assetID: UUID
    /// Ranch civil date, YYYY-MM-DD.
    let dueDate: String
    let materials: [WorkRequestMaterialPayload]
    let attachmentIDs: [String]

    enum CodingKeys: String, CodingKey {
        case description, area, materials
        case assetID = "asset_id"
        case dueDate = "due_date"
        case attachmentIDs = "attachment_ids"
    }
}

/// When a work request is due: a number of weeks from today, or a date the person picks.
enum WorkRequestDueChoice: Hashable {
    case weeks(Int)
    case pickedDate

    static let weekOptions = [1, 2, 3, 4]

    var label: String {
        switch self {
        case .weeks(let count): count == 1 ? "1 week" : "\(count) weeks"
        case .pickedDate: "Pick a date"
        }
    }

    func dueDate(picked: Date, today: Date = Date(), calendar: Calendar = .current) -> Date {
        let start = calendar.startOfDay(for: today)
        switch self {
        case .weeks(let count):
            return calendar.date(byAdding: .day, value: 7 * count, to: start) ?? start
        case .pickedDate:
            return calendar.startOfDay(for: picked)
        }
    }

    /// Dates the picker allows: today through one year ahead, matching the server.
    static func allowedRange(today: Date = Date(), calendar: Calendar = .current) -> ClosedRange<Date> {
        let start = calendar.startOfDay(for: today)
        return start ... (calendar.date(byAdding: .day, value: 366, to: start) ?? start)
    }

    static func apiString(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }
}

struct WorkRequestIntakeDraft {
    var description = ""
    var area = ""
    var assetID: UUID?
    var dueChoice: WorkRequestDueChoice?
    var pickedDueDate = Calendar.current.date(
        byAdding: .day, value: 7, to: Calendar.current.startOfDay(for: Date())
    ) ?? Date()
    var materials: [WorkRequestMaterial] = []
    var attachmentIDs: [String] = []
    var idempotencyKey = UUID().uuidString
    private(set) var frozenSubmission: WorkRequestSubmission?
    private(set) var frozenIdempotencyKey: String?

    var hasFrozenSubmission: Bool { frozenSubmission != nil }

    func resolvedDueDate(today: Date = Date(), calendar: Calendar = .current) -> Date? {
        dueChoice?.dueDate(picked: pickedDueDate, today: today, calendar: calendar)
    }

    func payload(validAssetIDs: Set<UUID>? = nil) throws -> WorkRequestSubmission {
        try WorkRequestPayload.make(
            description: description,
            area: area,
            assetID: assetID,
            validAssetIDs: validAssetIDs,
            dueDate: resolvedDueDate(),
            materials: materials,
            attachmentIDs: attachmentIDs
        )
    }

    mutating func beginSubmissionAttempt(validAssetIDs: Set<UUID>? = nil) throws -> (WorkRequestSubmission, String) {
        if let frozenSubmission, let frozenIdempotencyKey {
            return (frozenSubmission, frozenIdempotencyKey)
        }
        let payload = try self.payload(validAssetIDs: validAssetIDs)
        let key = idempotencyKey
        frozenSubmission = payload
        frozenIdempotencyKey = key
        return (payload, key)
    }

    mutating func submit(
        validAssetIDs: Set<UUID>? = nil,
        using sender: (WorkRequestSubmission, String) async throws -> SubmittedWorkRequest
    ) async throws -> SubmittedWorkRequest {
        let (payload, key) = try beginSubmissionAttempt(validAssetIDs: validAssetIDs)
        do {
            return try await sender(payload, key)
        } catch {
            recordSubmissionFailure(error)
            throw error
        }
    }

    /// Unfreezes the draft when the server rejects the payload with a 4xx client/validation error.
    mutating func recordSubmissionFailure(_ error: Error) {
        if error.isClientValidationError {
            releaseFrozenSubmission()
        }
    }

    /// Clears the frozen retry and rotates the key. The edited draft can then be submitted as a new request.
    /// Uploaded attachment IDs are dropped too: a rejection can mean they expired or were refused,
    /// so the next attempt uploads the selected photos again.
    mutating func releaseFrozenSubmission() {
        frozenSubmission = nil
        frozenIdempotencyKey = nil
        attachmentIDs = []
        idempotencyKey = UUID().uuidString
    }

    @discardableResult
    mutating func replacePhotoSelection() -> Bool {
        guard frozenSubmission == nil else { return false }
        attachmentIDs = []
        idempotencyKey = UUID().uuidString
        return true
    }

    mutating func resetAfterSuccessfulSubmission() {
        self = WorkRequestIntakeDraft()
    }
}

struct WorkRequestMaterialPayload: Codable {
    let name: String
    let quantity: String
    let unit: String
    let note: String
}

struct SubmittedWorkRequest: Codable, Identifiable {
    let id: UUID
    let requestNumber: String
    let intakeState: String
    let idempotentReplay: Bool?
    /// Absent when the server predates due dates and dropped the requested one.
    var dueDate: String? = nil

    enum CodingKeys: String, CodingKey {
        case id
        case requestNumber = "request_number"
        case intakeState = "intake_state"
        case idempotentReplay = "idempotent_replay"
        case dueDate = "due_date"
    }
}

enum WorkRequestPayload {
    static func make(
        description: String,
        area: String,
        assetID: UUID?,
        validAssetIDs: Set<UUID>? = nil,
        dueDate: Date?,
        calendar: Calendar = .current,
        materials: [WorkRequestMaterial],
        attachmentIDs: [String]
    ) throws -> WorkRequestSubmission {
        let report = description.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !report.isEmpty else { throw PropertyAPIError.serverMessage("Describe the work is required.") }
        // The server stores every work request as a task, and every task needs a non-pseudo parent asset (migrations 017/018).
        guard let assetID else { throw PropertyAPIError.serverMessage("Choose an asset.") }
        if let validAssetIDs, !validAssetIDs.contains(assetID) {
            throw PropertyAPIError.serverMessage("Choose an equipment or property asset, not a display group.")
        }
        guard let dueDate else { throw PropertyAPIError.serverMessage("Choose a due date.") }
        let location = area.trimmingCharacters(in: .whitespacesAndNewlines)
        var materialPayloads: [WorkRequestMaterialPayload] = []
        for material in materials {
            let trimmedName = material.name.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmedName.isEmpty else { continue }
            guard let quantity = WorkRequestQuantities.accepted(material.quantity) else {
                throw PropertyAPIError.serverMessage(
                    "Enter a positive quantity for \(trimmedName), or remove that material."
                )
            }
            materialPayloads.append(
                WorkRequestMaterialPayload(
                    name: trimmedName,
                    quantity: quantity,
                    unit: material.unit.trimmingCharacters(in: .whitespacesAndNewlines),
                    note: material.note.trimmingCharacters(in: .whitespacesAndNewlines)
                )
            )
        }
        return WorkRequestSubmission(
            description: report,
            area: location.isEmpty ? nil : location,
            assetID: assetID,
            dueDate: WorkRequestDueChoice.apiString(dueDate, calendar: calendar),
            materials: materialPayloads,
            attachmentIDs: attachmentIDs
        )
    }
}
