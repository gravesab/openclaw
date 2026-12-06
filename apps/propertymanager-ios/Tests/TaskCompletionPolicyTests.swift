import XCTest
@testable import PropertyManager

final class TaskCompletionPolicyTests: XCTestCase {
    func testZeroIsAValidExplicitMeterReading() {
        XCTAssertEqual(TaskCompletionPolicy.meterValue("0"), 0)
        XCTAssertEqual(TaskCompletionPolicy.meterValue(" 0.0 "), 0)
        XCTAssertNil(TaskCompletionPolicy.meterValue(""))
        XCTAssertNil(TaskCompletionPolicy.meterValue("-1"))
        XCTAssertNil(TaskCompletionPolicy.meterValue("not a reading"))
    }

    func testActiveRuntimeMeterRequiresConfirmationForCalendarTask() throws {
        let requirement = TaskCompletionPolicy.requirement(
            scheduleKind: "calendar",
            hasLinkedAsset: true,
            asset: try asset(
                meterType: "runtime_hours",
                activatedAt: "2026-08-29T12:00:00Z"
            )
        )

        XCTAssertEqual(
            requirement,
            .confirmationRequired(currentValue: 0, unit: "hrs")
        )
        XCTAssertFalse(TaskCompletionPolicy.canSubmit(
            requirement: requirement,
            confirmedCurrent: false,
            enteredValue: ""
        ))
        XCTAssertTrue(TaskCompletionPolicy.canSubmit(
            requirement: requirement,
            confirmedCurrent: false,
            enteredValue: "0"
        ))
        XCTAssertTrue(TaskCompletionPolicy.canSubmit(
            requirement: requirement,
            confirmedCurrent: true,
            enteredValue: ""
        ))
    }

    func testZeroMeansNoChangeAndConfirmsTheCurrentReading() {
        let requirement = TaskCompletionMeterRequirement.confirmationRequired(currentValue: 412, unit: "hrs")
        func submit(_ text: String, confirmed: Bool = false) -> (Double?, Bool) {
            let result = TaskCompletionPolicy.meterSubmission(
                requirement: requirement, confirmedCurrent: confirmed, enteredValue: text
            )
            return (result.value, result.confirmCurrent)
        }

        XCTAssertTrue(submit("0") == (nil, true))
        XCTAssertTrue(submit("415.5") == (415.5, false))
        XCTAssertTrue(submit("", confirmed: true) == (nil, true))
        XCTAssertTrue(submit("") == (nil, false))
        let none = TaskCompletionPolicy.meterSubmission(requirement: .none, confirmedCurrent: false, enteredValue: "0")
        XCTAssertNil(none.value)
        XCTAssertFalse(none.confirmCurrent)
    }

    func testProposedRuntimeMeterRequiresExplicitActivation() throws {
        let requirement = TaskCompletionPolicy.requirement(
            scheduleKind: "calendar",
            hasLinkedAsset: true,
            asset: try asset(meterType: "none", proposedType: "runtime_hours")
        )

        XCTAssertEqual(
            requirement,
            .activationRequired(meterType: "runtime_hours", unit: "hrs")
        )
        XCTAssertFalse(TaskCompletionPolicy.canSubmit(
            requirement: requirement,
            confirmedCurrent: true,
            enteredValue: "0"
        ))
    }

    func testMeterScheduledTaskWithoutAssetFailsClosed() {
        let requirement = TaskCompletionPolicy.requirement(
            scheduleKind: "meter",
            hasLinkedAsset: false,
            asset: nil
        )

        guard case .unavailable = requirement else {
            return XCTFail("Meter-scheduled task must fail closed without an asset")
        }
        XCTAssertFalse(TaskCompletionPolicy.canSubmit(
            requirement: requirement,
            confirmedCurrent: true,
            enteredValue: "0"
        ))
    }

    private func asset(
        meterType: String,
        activatedAt: String? = nil,
        proposedType: String? = nil
    ) throws -> RanchAsset {
        var json: [String: Any] = [
            "id": UUID().uuidString,
            "external_id": "TEST-ASSET",
            "name": "Test asset",
            "meter": [
                "meter_type": meterType,
                "current_value": 0,
                "unit": meterType == "runtime_hours" ? "hrs" : "",
                "activated": meterType != "none",
            ],
        ]
        if let activatedAt {
            json["meter_activated_at"] = activatedAt
        }
        if let proposedType {
            json["proposed_meter"] = [
                "meter_type": proposedType,
                "unit": proposedType == "runtime_hours" ? "hrs" : "",
            ]
        }
        return try JSONDecoder.propertyManager.decode(
            RanchAsset.self,
            from: JSONSerialization.data(withJSONObject: json)
        )
    }
}

private extension JSONDecoder {
    static var propertyManager: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }
}

final class TaskToDoFilterTests: XCTestCase {
    private let now = ISO8601DateFormatter().date(from: "2026-10-01T15:00:00Z")!
    private let utc: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    func testCompletedMonthlyTaskLeavesToDoEvenWithLongWarningWindow() throws {
        let completed = try task(nextDue: "2026-11-01T15:00:00Z", warningDays: 30)
        XCTAssertFalse(completed.isToDo(now: now, calendar: utc))
    }

    func testCompletedDailyTaskLeavesToDoUntilTomorrow() throws {
        XCTAssertFalse(try task(nextDue: "2026-10-02T15:00:00Z").isToDo(now: now, calendar: utc))
        XCTAssertFalse(try task(nextDue: "2026-10-02T00:00:00Z").isToDo(now: now, calendar: utc))
    }

    func testPastDueAndDueLaterTodayStayInToDo() throws {
        XCTAssertTrue(try task(nextDue: "2026-09-20T12:00:00Z").isToDo(now: now, calendar: utc))
        XCTAssertTrue(try task(nextDue: "2026-10-01T23:59:00Z").isToDo(now: now, calendar: utc))
    }

    func testRunHourDueTaskStaysInToDo() throws {
        XCTAssertTrue(try task(nextDue: "2027-06-01T12:00:00Z", dueMeter: true).isToDo(now: now, calendar: utc))
    }

    func testToDoIsTheDefaultFilter() {
        XCTAssertEqual(TaskFilter.allCases.first, .toDo)
    }

    private func task(nextDue: String, warningDays: Int = 7, dueMeter: Bool = false) throws -> MaintenanceTask {
        let json: [String: Any] = [
            "id": UUID().uuidString, "area": "Equipment", "item": "Adjust wear plate", "category_name": "Equipment",
            "priority": "Medium", "frequency": "Monthly", "next_due": nextDue, "warning_days": warningDays,
            "is_active": true, "due_meter": dueMeter,
        ]
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(MaintenanceTask.self, from: JSONSerialization.data(withJSONObject: json))
    }
}

final class WorkRequestTaskFilterTests: XCTestCase {
    private func task(origin: String, workRequestID: UUID? = nil, nextDue: String = "2027-03-01T18:00:00Z") throws -> MaintenanceTask {
        var json: [String: Any] = [
            "id": UUID().uuidString, "area": "North barn", "item": "Gate latch is bent",
            "category_name": "House", "priority": "Medium", "frequency": "One time",
            "next_due": nextDue, "origin": origin,
        ]
        if let workRequestID { json["work_request_id"] = workRequestID.uuidString }
        return try JSONDecoder.propertyManager.decode(
            MaintenanceTask.self, from: JSONSerialization.data(withJSONObject: json)
        )
    }

    func testWorkRequestTasksHaveTheirOwnFilterAndBadge() throws {
        let request = try task(origin: "owner", workRequestID: UUID())
        let owner = try task(origin: "owner")
        let manual = try task(origin: "manufacturer")

        XCTAssertTrue(request.isWorkRequest)
        XCTAssertEqual(request.originLabel, "Work request")
        XCTAssertEqual(owner.originLabel, "Owner-added")

        XCTAssertTrue(OriginFilter.workRequest.includes(request))
        XCTAssertFalse(OriginFilter.workRequest.includes(owner))
        XCTAssertFalse(OriginFilter.owner.includes(request))
        XCTAssertTrue(OriginFilter.owner.includes(owner))
        XCTAssertTrue(OriginFilter.manufacturer.includes(manual))
        XCTAssertTrue(OriginFilter.all.includes(request))
    }

    func testOnlyTheWorkRequestFilterShowsWorkPastTheTwoWeekWindow() {
        XCTAssertTrue(OriginFilter.workRequest.showsBeyondSchedulingWindow)
        XCTAssertFalse(OriginFilter.all.showsBeyondSchedulingWindow)
        XCTAssertFalse(OriginFilter.owner.showsBeyondSchedulingWindow)
    }

    @MainActor
    func testWorkRequestsListEveryOpenRequestSoonestDueFirst() throws {
        func iso(daysFromNow days: Int) -> String {
            ISO8601DateFormatter().string(from: Date().addingTimeInterval(Double(days) * 86_400))
        }
        let store = PropertyStore()
        let later = try task(origin: "owner", workRequestID: UUID(), nextDue: iso(daysFromNow: 30))
        let soon = try task(origin: "owner", workRequestID: UUID(), nextDue: iso(daysFromNow: 7))
        let ordinary = try task(origin: "owner", nextDue: iso(daysFromNow: -1))
        store.tasks = [later, ordinary, soon]
        store.filter = .toDo
        store.originFilter = .workRequest

        let sections = store.groupedTasks
        XCTAssertEqual(sections.count, 1)
        XCTAssertEqual(sections.first?.name, OriginFilter.workRequestSectionName)
        // To Do would hide both (due next week and next month); Work Requests shows them, soonest first.
        XCTAssertEqual(sections.first?.tasks.map(\.id), [soon.id, later.id])

        store.originFilter = .all
        XCTAssertFalse(store.filteredTasks.contains { $0.id == later.id })
    }

    @MainActor
    func testRescheduledWorkRequestStaysInTheWorkRequestsView() throws {
        let store = PropertyStore()
        let request = try task(origin: "owner", workRequestID: UUID())
        store.tasks = [request]
        // Rescheduled past the window: other views drop it, Work Requests keeps listing it.
        store.showBypassed(request, keepListed: false)
        store.originFilter = .all
        store.filter = .all
        XCTAssertFalse(store.filteredTasks.contains { $0.id == request.id })
        store.originFilter = .workRequest
        XCTAssertTrue(store.filteredTasks.contains { $0.id == request.id })
    }

    @MainActor
    func testCompletedWorkRequestTaskLeavesTheList() throws {
        let store = PropertyStore()
        var request = try task(origin: "owner", workRequestID: UUID())
        store.tasks = [request]
        request.isActive = false
        store.showCleared(request)
        XCTAssertTrue(store.tasks.isEmpty)
    }
}
