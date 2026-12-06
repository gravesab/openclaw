import Foundation

enum PropertyAPIError: LocalizedError {
    case invalidURL
    case serverMessage(String)
    case httpStatus(Int, String)
    case lowerReadingConfirmation(LowerReadingPreview)

    var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "Invalid API URL."
        case .serverMessage(let message), .httpStatus(_, let message):
            return message
        case .lowerReadingConfirmation:
            return "Reading is lower than current. Confirmation required."
        }
    }

    /// True for HTTP 4xx client/validation rejections where retrying the exact same payload cannot succeed.
    var isClientValidationError: Bool {
        if case .httpStatus(let code, _) = self {
            return (400 ... 499).contains(code) && code != 408 && code != 429
        }
        return false
    }
}

extension Error {
    /// SwiftUI cancels `.task` / `.refreshable` work when a view disappears or a tab changes; that is not a failure.
    var isCancellation: Bool {
        if self is CancellationError { return true }
        return (self as? URLError)?.code == .cancelled
    }

    var isClientValidationError: Bool {
        (self as? PropertyAPIError)?.isClientValidationError ?? false
    }
}

/// Shared HTTP client for PropertyManager REST API.
/// Asset/meter endpoints use `/v1/`; task endpoints remain at root (Phase 1 API).
final class PropertyAPIClient {
    let baseURLString: String
    var apiKey: String?
    var operatorPIN: String?
    var operatorIdentity: String?

    /// Shared by AssetAPIClient / task fetch extensions in other files.
    let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }()

    init(baseURLString: String, apiKey: String? = nil, operatorPIN: String? = nil, operatorIdentity: String? = nil) {
        self.baseURLString = baseURLString.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        self.apiKey = apiKey
        self.operatorPIN = operatorPIN
        self.operatorIdentity = operatorIdentity
    }

    func makeURL(_ path: String, versioned: Bool = false) throws -> URL {
        let prefix = versioned ? "/v1" : ""
        let normalized = path.hasPrefix("/") ? path : "/\(path)"
        guard let url = URL(string: baseURLString + prefix + normalized) else {
            throw PropertyAPIError.invalidURL
        }
        return url
    }

    func applyAuth(to request: inout URLRequest) {
        if let apiKey, !apiKey.isEmpty {
            request.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
            request.setValue(apiKey, forHTTPHeaderField: "X-API-Key")
        }
        if let operatorPIN, !operatorPIN.isEmpty {
            request.setValue(operatorPIN, forHTTPHeaderField: "X-Operator-PIN")
        }
        if let operatorIdentity, !operatorIdentity.isEmpty {
            request.setValue(operatorIdentity, forHTTPHeaderField: "X-Operator-Identity")
        }
    }

    func authorizedRequest(url: URL, method: String = "GET") -> URLRequest {
        var request = URLRequest(url: url)
        request.httpMethod = method
        applyAuth(to: &request)
        return request
    }

    func validate(_ response: URLResponse, data: Data) throws {
        guard let http = response as? HTTPURLResponse else { return }
        guard (200 ... 299).contains(http.statusCode) else {
            if let err = try? JSONDecoder().decode(APIErrorBody.self, from: data) {
                let message = err.message ?? err.error ?? err.code ?? "HTTP \(http.statusCode)"
                throw PropertyAPIError.httpStatus(http.statusCode, message)
            }
            throw PropertyAPIError.httpStatus(http.statusCode, "HTTP \(http.statusCode)")
        }
    }

    // MARK: - Health

    func health() async throws -> APIHealth {
        let url = try makeURL("/health")
        let request = authorizedRequest(url: url)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(APIHealth.self, from: data)
    }

    func authCheck() async throws {
        let url = try makeURL("/auth/check")
        let request = authorizedRequest(url: url)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
    }

    // MARK: - Categories

    func fetchCategories() async throws -> [MaintenanceCategory] {
        let url = try makeURL("/categories")
        let request = authorizedRequest(url: url)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode([MaintenanceCategory].self, from: data)
    }

    func deleteCategory(id: UUID, reassignTo: String? = nil) async throws -> CategoryDeleteResult {
        let url = try makeURL("/categories/\(id.uuidString)")
        var request = URLRequest(url: url)
        request.httpMethod = "DELETE"
        applyAuth(to: &request)
        if let reassignTo, !reassignTo.isEmpty {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: ["reassign_to": reassignTo])
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(CategoryDeleteResult.self, from: data)
    }

    // MARK: - Tasks

    func fetchTasks() async throws -> [MaintenanceTask] {
        let url = try makeURL("/tasks")
        let request = authorizedRequest(url: url)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode([MaintenanceTask].self, from: data)
    }

    func updateTask(id: UUID, fields: [String: Any]) async throws -> MaintenanceTask {
        let url = try makeURL("/tasks/\(id.uuidString)")
        var request = URLRequest(url: url)
        request.httpMethod = "PATCH"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        applyAuth(to: &request)
        request.httpBody = try JSONSerialization.data(withJSONObject: fields)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(MaintenanceTask.self, from: data)
    }

    func replaceParts(taskID: UUID, parts: [[String: Any]]) async throws -> MaintenanceTask {
        let request = try replacePartsRequest(taskID: taskID, parts: parts)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(MaintenanceTask.self, from: data)
    }

    func replacePartsRequest(taskID: UUID, parts: [[String: Any]]) throws -> URLRequest {
        let url = try makeURL("/tasks/\(taskID.uuidString)/parts")
        var request = URLRequest(url: url)
        request.httpMethod = "PUT"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        applyAuth(to: &request)
        request.httpBody = try JSONSerialization.data(withJSONObject: parts)
        return request
    }

    func deleteTask(id: UUID) async throws {
        let url = try makeURL("/tasks/\(id.uuidString)")
        var request = URLRequest(url: url)
        request.httpMethod = "DELETE"
        applyAuth(to: &request)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
    }

    func completeTask(
        id: UUID,
        note: String?,
        meterValueAtCompletion: Double? = nil,
        confirmCurrentMeter: Bool = false
    ) async throws -> MaintenanceTask {
        let url = try makeURL("/tasks/\(id.uuidString)/complete")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        applyAuth(to: &request)
        var body: [String: Any] = ["note": note ?? ""]
        if let meterValueAtCompletion {
            body["meter_value_at_completion"] = meterValueAtCompletion
        } else if confirmCurrentMeter {
            body["confirm_current_meter"] = true
        }
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(MaintenanceTask.self, from: data)
    }

    func skipTask(id: UUID, note: String?) async throws -> MaintenanceTask {
        var body: [String: Any] = [:]
        if let note { body["note"] = note }
        return try await postTaskSchedule(id: id, path: "skip", body: body)
    }

    func rescheduleTask(id: UUID, body: [String: Any]) async throws -> MaintenanceTask {
        try await postTaskSchedule(id: id, path: "reschedule", body: body)
    }

    private func postTaskSchedule(id: UUID, path: String, body: [String: Any]) async throws -> MaintenanceTask {
        let url = try makeURL("/tasks/\(id.uuidString)/\(path)")
        var request = authorizedRequest(url: url, method: "POST")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(MaintenanceTask.self, from: data)
    }

    func fetchScheduleEvents(taskID: UUID) async throws -> [TaskScheduleEvent] {
        let url = try makeURL("/tasks/\(taskID.uuidString)")
        let request = authorizedRequest(url: url)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(TaskScheduleEventsBody.self, from: data).scheduleEvents
    }

    func uploadWorkRequestPhoto(_ jpeg: Data, idempotencyKey: String) async throws -> String {
        let issueURL = try makeURL("/v1/work-requests/attachments")
        var issue = authorizedRequest(url: issueURL, method: "POST")
        issue.setValue("application/json", forHTTPHeaderField: "Content-Type")
        issue.setValue(idempotencyKey, forHTTPHeaderField: "Idempotency-Key")
        issue.httpBody = try JSONSerialization.data(withJSONObject: ["content_type": "image/jpeg", "byte_size": jpeg.count])
        let (issueData, issueResponse) = try await URLSession.shared.data(for: issue)
        try validate(issueResponse, data: issueData)
        let operation = try decoder.decode(WorkRequestAttachmentIssue.self, from: issueData)

        let uploadURL = try makeURL("/v1/work-requests/attachments/\(operation.attachmentID)/content")
        var upload = authorizedRequest(url: uploadURL, method: "PUT")
        upload.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
        upload.setValue(idempotencyKey, forHTTPHeaderField: "Idempotency-Key")
        upload.httpBody = jpeg
        let (uploadData, uploadResponse) = try await URLSession.shared.data(for: upload)
        try validate(uploadResponse, data: uploadData)
        return operation.attachmentID
    }

    func submitWorkRequest(_ payload: WorkRequestSubmission, idempotencyKey: String) async throws -> SubmittedWorkRequest {
        let url = try makeURL("/v1/work-requests")
        var request = authorizedRequest(url: url, method: "POST")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue(idempotencyKey, forHTTPHeaderField: "Idempotency-Key")
        request.httpBody = try JSONEncoder().encode(payload)
        let (data, response) = try await URLSession.shared.data(for: request)
        try validate(response, data: data)
        return try decoder.decode(SubmittedWorkRequest.self, from: data)
    }
}

struct APIErrorBody: Codable {
    var code: String?
    var message: String?
    var error: String?
    var field: String?
}

private struct TaskScheduleEventsBody: Decodable {
    let scheduleEvents: [TaskScheduleEvent]

    enum CodingKeys: String, CodingKey { case scheduleEvents = "schedule_events" }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        scheduleEvents = try c.decodeIfPresent([TaskScheduleEvent].self, forKey: .scheduleEvents) ?? []
    }
}

private struct WorkRequestAttachmentIssue: Codable {
    let attachmentID: String

    enum CodingKeys: String, CodingKey { case attachmentID = "attachment_id" }
}

struct APIHealth: Codable {
    var status: String?
    var service: String?
    var apiVersion: String?
    var dbMode: String?
    var schemaVersion: String?

    enum CodingKeys: String, CodingKey {
        case status, service
        case apiVersion = "api_version"
        case dbMode = "db_mode"
        case schemaVersion = "schema_version"
    }
}

struct CategoryDeleteResult: Codable {
    var deleted: Bool?
    var categoryId: String?
    var categoryName: String?
    var reassignedTo: String?
    var tasksReassigned: Int?

    enum CodingKeys: String, CodingKey {
        case deleted
        case categoryId = "category_id"
        case categoryName = "category_name"
        case reassignedTo = "reassigned_to"
        case tasksReassigned = "tasks_reassigned"
    }
}
