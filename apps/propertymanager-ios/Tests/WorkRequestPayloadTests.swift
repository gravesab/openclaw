import XCTest
@testable import PropertyManager

final class WorkRequestPayloadTests: XCTestCase {
    private let asset = UUID()
    private let due = Calendar.current.date(byAdding: .day, value: 14, to: Calendar.current.startOfDay(for: Date()))!

    func testPayloadRequiresDescriptionAndAsset() throws {
        XCTAssertThrowsError(try WorkRequestPayload.make(
            description: " ", area: "North barn", assetID: asset, dueDate: due, materials: [], attachmentIDs: []
        ))
        // The server rejects a request without an asset (migration 017), even with an area.
        XCTAssertThrowsError(try WorkRequestPayload.make(
            description: "Leak", area: "North barn", assetID: nil, dueDate: due, materials: [], attachmentIDs: []
        ))
        let payload = try WorkRequestPayload.make(
            description: "Leak", area: " ", assetID: asset, dueDate: due, materials: [], attachmentIDs: []
        )
        XCTAssertNil(payload.area)
        let json = String(data: try JSONEncoder().encode(payload), encoding: .utf8) ?? ""
        XCTAssertTrue(json.contains(asset.uuidString))
    }

    func testPayloadRetainsDraftMaterialButNeverStoragePath() throws {
        var material = WorkRequestMaterial()
        material.name = "PVC fitting"
        material.quantity = "2"
        material.unit = "each"
        let payload = try WorkRequestPayload.make(
            description: "Leak behind wash rack", area: "North barn", assetID: asset, dueDate: due,
            materials: [material], attachmentIDs: ["opaque-attachment-id"]
        )
        let json = String(data: try JSONEncoder().encode(payload), encoding: .utf8) ?? ""
        XCTAssertTrue(json.contains("opaque-attachment-id"))
        XCTAssertFalse(json.localizedCaseInsensitiveContains("storage_path"))
        XCTAssertFalse(json.localizedCaseInsensitiveContains("file://"))
        XCTAssertEqual(payload.materials.first?.name, "PVC fitting")
    }

    func testRecoverableFailureRetainsFullDraftAttachmentsAndIdempotencyKeyForRetry() async throws {
        let description = String(repeating: "Leaking wash-rack water line. ", count: 399)
            + "Leaking wash-rack water line."
        let attachmentIDs = ["opaque-photo-one", "opaque-photo-two"]
        var draft = WorkRequestIntakeDraft()
        draft.description = description
        draft.area = "North barn"
        draft.assetID = asset
        draft.dueChoice = .weeks(1)
        draft.attachmentIDs = attachmentIDs
        let originalKey = draft.idempotencyKey
        var attempts: [(WorkRequestSubmission, String)] = []

        do {
            _ = try await draft.submit { payload, key in
                attempts.append((payload, key))
                throw PropertyAPIError.serverMessage("Temporary network failure")
            }
            XCTFail("The simulated first submission must fail")
        } catch {
            // A recoverable failure must not mutate the draft used by Retry.
        }

        let submitted = try await draft.submit { payload, key in
            attempts.append((payload, key))
            return SubmittedWorkRequest(
                id: UUID(), requestNumber: "WR-1", intakeState: "submitted", idempotentReplay: true
            )
        }

        XCTAssertEqual(submitted.intakeState, "submitted")
        XCTAssertEqual(attempts.count, 2)
        XCTAssertEqual(attempts.map { $0.0.description }, [description, description])
        XCTAssertEqual(attempts.map { $0.0.attachmentIDs }, [attachmentIDs, attachmentIDs])
        XCTAssertEqual(attempts.map { $0.1 }, [originalKey, originalKey])
    }

    func testReplacingPhotosInvalidatesUploadedAttachmentsAndRetryKey() {
        var draft = WorkRequestIntakeDraft()
        draft.attachmentIDs = ["opaque-photo-one"]
        let originalKey = draft.idempotencyKey

        draft.replacePhotoSelection()

        XCTAssertTrue(draft.attachmentIDs.isEmpty)
        XCTAssertNotEqual(draft.idempotencyKey, originalKey)
    }

    func testNamedMaterialWithoutQuantityIsRejected() {
        var material = WorkRequestMaterial()
        material.name = "replacement valve"
        XCTAssertThrowsError(try WorkRequestPayload.make(
            description: "The north barn trough is leaking.",
            area: "North barn",
            assetID: asset, dueDate: due,
            materials: [material],
            attachmentIDs: []
        ))
    }

    func testRetryAfterEditsResendsTheOriginalPayloadAndKey() async throws {
        var draft = WorkRequestIntakeDraft()
        draft.description = "The north barn trough is leaking."
        draft.area = "North barn"
        draft.assetID = asset
        draft.dueChoice = .weeks(1)
        draft.attachmentIDs = ["opaque-photo-one"]
        let originalKey = draft.idempotencyKey
        var attempts: [(WorkRequestSubmission, String)] = []

        do {
            _ = try await draft.submit { payload, key in
                attempts.append((payload, key))
                throw PropertyAPIError.serverMessage("Temporary network failure")
            }
            XCTFail("The simulated first submission must fail")
        } catch {}

        draft.description = "Changed after the first attempt."
        draft.area = "South barn"
        _ = try await draft.submit { payload, key in
            attempts.append((payload, key))
            return SubmittedWorkRequest(
                id: UUID(), requestNumber: "WR-2", intakeState: "submitted", idempotentReplay: true
            )
        }

        XCTAssertEqual(attempts.map(\.1), [originalKey, originalKey])
        XCTAssertEqual(attempts.map(\.0.description), [
            "The north barn trough is leaking.",
            "The north barn trough is leaking.",
        ])
        XCTAssertEqual(attempts.map(\.0.area), ["North barn", "North barn"])
        XCTAssertFalse(draft.replacePhotoSelection())
        XCTAssertEqual(draft.idempotencyKey, originalKey)
        XCTAssertEqual(draft.attachmentIDs, ["opaque-photo-one"])
    }

    func testSuccessfulSubmissionResetStartsWithNoPriorAttachments() {
        var draft = WorkRequestIntakeDraft()
        draft.description = "Leaking wash-rack water line"
        draft.area = "North barn"
        draft.assetID = asset
        draft.dueChoice = .weeks(1)
        draft.attachmentIDs = ["opaque-photo-one"]
        let originalKey = draft.idempotencyKey

        draft.resetAfterSuccessfulSubmission()

        XCTAssertTrue(draft.description.isEmpty)
        XCTAssertTrue(draft.area.isEmpty)
        XCTAssertTrue(draft.attachmentIDs.isEmpty)
        XCTAssertNotEqual(draft.idempotencyKey, originalKey)
    }

    func testPayloadRejectsPseudoOrUnlistedAssetID() throws {
        let pseudoAsset = UUID()
        let realAssets: Set<UUID> = [asset]

        XCTAssertThrowsError(try WorkRequestPayload.make(
            description: "Mower belt slipped",
            area: "Barn",
            assetID: pseudoAsset,
            validAssetIDs: realAssets, dueDate: due,
            materials: [],
            attachmentIDs: []
        ))

        let payload = try WorkRequestPayload.make(
            description: "Mower belt slipped",
            area: "Barn",
            assetID: asset,
            validAssetIDs: realAssets, dueDate: due,
            materials: [],
            attachmentIDs: []
        )
        XCTAssertEqual(payload.assetID, asset)
    }

    func testClientValidation4xxReleasesFrozenSubmissionForEditAndResubmit() async throws {
        var draft = WorkRequestIntakeDraft()
        draft.description = "Initial broken draft"
        draft.assetID = asset
        draft.dueChoice = .weeks(1)
        let originalKey = draft.idempotencyKey
        var attempts: [(WorkRequestSubmission, String)] = []

        do {
            _ = try await draft.submit(validAssetIDs: [asset]) { payload, key in
                attempts.append((payload, key))
                throw PropertyAPIError.httpStatus(400, "Validation rejected")
            }
            XCTFail("Expected HTTP 400 validation failure")
        } catch {}

        XCTAssertFalse(draft.hasFrozenSubmission)
        XCTAssertNotEqual(draft.idempotencyKey, originalKey)
        XCTAssertTrue(draft.replacePhotoSelection())

        let updatedAsset = UUID()
        draft.description = "Corrected draft description"
        draft.assetID = updatedAsset
        let submitted = try await draft.submit(validAssetIDs: [asset, updatedAsset]) { payload, key in
            attempts.append((payload, key))
            return SubmittedWorkRequest(
                id: UUID(), requestNumber: "WR-3", intakeState: "submitted", idempotentReplay: false
            )
        }

        XCTAssertEqual(submitted.requestNumber, "WR-3")
        XCTAssertEqual(attempts.count, 2)
        XCTAssertEqual(attempts[1].0.description, "Corrected draft description")
        XCTAssertEqual(attempts[1].0.assetID, updatedAsset)
        XCTAssertNotEqual(attempts[1].1, originalKey)
    }

    func testClientRejectionDropsUploadedAttachmentsSoPhotosUploadAgain() async {
        var draft = WorkRequestIntakeDraft()
        draft.description = "Photo was refused"
        draft.assetID = asset
        draft.dueChoice = .weeks(2)
        draft.attachmentIDs = ["expired-attachment"]

        do {
            _ = try await draft.submit(validAssetIDs: [asset]) { _, _ in
                throw PropertyAPIError.httpStatus(409, "ATTACHMENT_UNAVAILABLE")
            }
            XCTFail("Expected HTTP 409")
        } catch {}

        XCTAssertFalse(draft.hasFrozenSubmission)
        XCTAssertTrue(draft.attachmentIDs.isEmpty)
    }

    func testServer5xxAndTransientStatusesKeepFrozenRetryState() async throws {
        XCTAssertTrue(PropertyAPIError.httpStatus(400, "Bad Request").isClientValidationError)
        XCTAssertTrue(PropertyAPIError.httpStatus(409, "Conflict").isClientValidationError)
        XCTAssertTrue(PropertyAPIError.httpStatus(422, "Unprocessable").isClientValidationError)
        XCTAssertFalse(PropertyAPIError.httpStatus(408, "Timeout").isClientValidationError)
        XCTAssertFalse(PropertyAPIError.httpStatus(429, "Rate Limited").isClientValidationError)
        XCTAssertFalse(PropertyAPIError.httpStatus(500, "Server Error").isClientValidationError)

        var draft = WorkRequestIntakeDraft()
        draft.description = "Gate latch bent"
        draft.assetID = asset
        draft.dueChoice = .weeks(1)
        let originalKey = draft.idempotencyKey

        do {
            _ = try await draft.submit(validAssetIDs: [asset]) { _, _ in
                throw PropertyAPIError.httpStatus(500, "Temporary server error")
            }
            XCTFail("Expected HTTP 500 failure")
        } catch {}

        XCTAssertTrue(draft.hasFrozenSubmission)
        XCTAssertEqual(draft.idempotencyKey, originalKey)
    }

    func testPayloadRequiresDueDateAndSendsCivilDate() throws {
        XCTAssertThrowsError(try WorkRequestPayload.make(
            description: "Leak", area: "", assetID: asset, dueDate: nil, materials: [], attachmentIDs: []
        ))
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "America/Chicago")!
        let picked = calendar.date(from: DateComponents(year: 2026, month: 12, day: 18, hour: 23))!
        let payload = try WorkRequestPayload.make(
            description: "Leak", area: "", assetID: asset, dueDate: picked, calendar: calendar,
            materials: [], attachmentIDs: []
        )
        XCTAssertEqual(payload.dueDate, "2026-12-18")
        let json = String(data: try JSONEncoder().encode(payload), encoding: .utf8) ?? ""
        XCTAssertTrue(json.contains("\"due_date\":\"2026-12-18\""))
    }

    func testDueChoicesCountWeeksFromTodayOrUseThePickedDate() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "America/Chicago")!
        let today = calendar.date(from: DateComponents(year: 2026, month: 12, day: 4, hour: 15))!
        let expected = ["2026-12-11", "2026-12-18", "2026-12-25", "2027-01-01"]
        for (weeks, day) in zip(WorkRequestDueChoice.weekOptions, expected) {
            let due = WorkRequestDueChoice.weeks(weeks).dueDate(picked: today, today: today, calendar: calendar)
            XCTAssertEqual(WorkRequestDueChoice.apiString(due, calendar: calendar), day)
        }
        let picked = calendar.date(from: DateComponents(year: 2027, month: 2, day: 9, hour: 8))!
        let due = WorkRequestDueChoice.pickedDate.dueDate(picked: picked, today: today, calendar: calendar)
        XCTAssertEqual(WorkRequestDueChoice.apiString(due, calendar: calendar), "2027-02-09")
    }

    func testDraftWithoutDueChoiceCannotSubmit() async {
        var draft = WorkRequestIntakeDraft()
        draft.description = "Fence post down"
        draft.assetID = asset
        var sent = false
        do {
            _ = try await draft.submit(validAssetIDs: [asset]) { _, _ in
                sent = true
                return SubmittedWorkRequest(id: UUID(), requestNumber: "WR", intakeState: "submitted", idempotentReplay: nil)
            }
            XCTFail("A draft without a due date must not submit")
        } catch {}
        XCTAssertFalse(sent)
        XCTAssertFalse(draft.hasFrozenSubmission)
    }

    func testSubmittedResponseReportsWhetherTheServerKeptTheDueDate() throws {
        let kept = try JSONDecoder().decode(SubmittedWorkRequest.self, from: Data(
            #"{"id":"00000000-0000-0000-0000-000000000001","request_number":"1","intake_state":"submitted","due_date":"2026-12-18"}"#.utf8
        ))
        XCTAssertEqual(kept.dueDate, "2026-12-18")
        let dropped = try JSONDecoder().decode(SubmittedWorkRequest.self, from: Data(
            #"{"id":"00000000-0000-0000-0000-000000000001","request_number":"1","intake_state":"submitted"}"#.utf8
        ))
        XCTAssertNil(dropped.dueDate)
    }
}
