import PhotosUI
import SwiftUI
import UIKit

struct WorkRequestIntakeView: View {
    @EnvironmentObject private var store: PropertyStore
    @State private var draft = WorkRequestIntakeDraft()
    @State private var photoItems: [PhotosPickerItem] = []
    @State private var photos: [Data] = []
    @State private var isSubmitting = false
    @State private var confirmation: SubmittedWorkRequest?
    @State private var assistant = WorkRequestDraftAssistant()
    @State private var dictation = WorkRequestDictation()
    @State private var quantityEdits: [Int: String] = [:]
    @State private var isChoosingAsset = false
    @State private var isAskingDueDate = false
    @State private var isPickingDueDate = false
    /// Set while a prompt is open from Submit, so choosing finishes the submission.
    @State private var submitAfterPrompt = false

    var body: some View {
        Form {
            Section("Describe the work") {
                TextEditor(text: $draft.description)
                    .frame(minHeight: 180)
                    .accessibilityLabel("Describe the work")
                Button(dictation.isListening ? "Stop dictation" : "Dictate report") {
                    Task { await dictation.toggle() }
                }
                .accessibilityLabel(dictation.isListening ? "Stop dictation" : "Dictate report")
                if !dictation.transcript.isEmpty {
                    Text(dictation.transcript)
                        .accessibilityLabel("Dictation transcript")
                    Button("Add transcript to description") { insertTranscript() }
                        .accessibilityLabel("Add transcript to description")
                }
                Text(dictation.status)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            Section("Organize draft") {
                Button(assistant.isOrganizing ? "Organizing…" : "Organize draft") {
                    quantityEdits = [:]
                    assistant.organize(report: draft.description, using: AppleWorkRequestDraftGenerator())
                }
                .disabled(assistant.isOrganizing || draft.description.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .accessibilityLabel("Organize draft")
                if assistant.isOrganizing {
                    Button("Cancel organization") { assistant.cancel() }
                        .accessibilityLabel("Cancel organization")
                }
                Text(assistant.status)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                if let review = assistant.review {
                    reviewControls(review)
                }
            }
            Section {
                Picker("Asset", selection: $draft.assetID) {
                    Text("Choose an asset").tag(UUID?.none)
                    ForEach(selectableAssets) { asset in
                        Text(asset.name).tag(UUID?.some(asset.id))
                    }
                }
                TextField("Area or location (optional)", text: $draft.area)
                    .voiceInput($draft.area)
            } header: {
                Text("Location")
            } footer: {
                if selectableAssets.isEmpty {
                    Text("No assets are loaded. Refresh assets before submitting; every work request needs an asset.")
                } else {
                    Text("Every work request needs an asset. Add an area to say where on the asset.")
                }
            }
            Section {
                Picker("Due", selection: $draft.dueChoice) {
                    Text("Choose a due date").tag(WorkRequestDueChoice?.none)
                    ForEach(WorkRequestDueChoice.weekOptions, id: \.self) { weeks in
                        let choice = WorkRequestDueChoice.weeks(weeks)
                        Text(dueLabel(choice)).tag(WorkRequestDueChoice?.some(choice))
                    }
                    Text(WorkRequestDueChoice.pickedDate.label).tag(WorkRequestDueChoice?.some(.pickedDate))
                }
                if draft.dueChoice == .pickedDate {
                    DatePicker(
                        "Due date",
                        selection: $draft.pickedDueDate,
                        in: WorkRequestDueChoice.allowedRange(),
                        displayedComponents: .date
                    )
                }
            } header: {
                Text("Due date")
            } footer: {
                Text("Every work request needs a due date.")
            }
            Section("Photos") {
                PhotosPicker("Add photos", selection: $photoItems, maxSelectionCount: 5, matching: .images)
                if !photos.isEmpty { Text("\(photos.count) photo(s) ready to upload") }
            }
            Section("Draft parts or materials") {
                ForEach($draft.materials) { $material in
                    VStack(alignment: .leading) {
                        TextField("Name", text: $material.name)
                            .voiceInput($material.name)
                        HStack {
                            TextField("Quantity", text: $material.quantity).keyboardType(.decimalPad)
                            TextField("Unit", text: $material.unit)
                                .voiceInput($material.unit)
                        }
                        TextField("Note", text: $material.note)
                            .voiceInput($material.note)
                    }
                }
                Button("Add material") { draft.materials.append(.manualEntry()) }
            }
            if draft.hasFrozenSubmission {
                Section("Retry") {
                    Text("A submission already started. Retry sends that same request.")
                    Button("Start a new request") { draft.releaseFrozenSubmission() }
                        .accessibilityLabel("Start a new request")
                }
            }
            Section {
                Button(submitTitle) { submitTapped() }
                    .disabled(isSubmitting)
                    .accessibilityLabel(submitTitle)
            } footer: {
                Text("Organize draft stays on this device. Submit sends the reviewed request and selected photos to the configured PropertyManager service. Submitting does not schedule maintenance, change meters, purchase materials, or create a cost.")
            }
        }
        .navigationTitle("Submit Work Request")
        .onDisappear { dictation.stop() }
        .onChange(of: draft.description) { _, newValue in
            assistant.invalidateIfReportChanged(newValue)
        }
        .onChange(of: photoItems) { _, newItems in
            guard draft.replacePhotoSelection() else {
                store.errorMessage = "Retry sends the original request. Start a new request before changing photos."
                return
            }
            Task {
                photos = await newItems.asyncCompactMap { item in
                    guard let data = try? await item.loadTransferable(type: Data.self),
                          let image = UIImage(data: data) else { return nil }
                    return image.jpegData(compressionQuality: 0.9)
                }
            }
        }
        .sheet(isPresented: $isChoosingAsset, onDismiss: continueSubmitAfterPrompt) {
            WorkRequestAssetPrompt(assets: selectableAssets) { asset in
                draft.assetID = asset.id
                submitAfterPrompt = true
                isChoosingAsset = false
            }
        }
        .confirmationDialog(
            "Due date required",
            isPresented: $isAskingDueDate,
            titleVisibility: .visible
        ) {
            ForEach(WorkRequestDueChoice.weekOptions, id: \.self) { weeks in
                let choice = WorkRequestDueChoice.weeks(weeks)
                Button(dueLabel(choice)) {
                    draft.dueChoice = choice
                    Task { await submit() }
                }
            }
            Button("Pick a date…") {
                draft.dueChoice = .pickedDate
                isPickingDueDate = true
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Every work request needs a due date. When should this work be done?")
        }
        .sheet(isPresented: $isPickingDueDate, onDismiss: continueSubmitAfterPrompt) {
            WorkRequestDueDatePrompt(
                date: $draft.pickedDueDate,
                onSubmit: {
                    submitAfterPrompt = true
                    isPickingDueDate = false
                },
                onCancel: {
                    draft.dueChoice = nil
                    isPickingDueDate = false
                }
            )
        }
        .alert("Work request submitted", isPresented: Binding(get: { confirmation != nil }, set: { if !$0 { confirmation = nil } })) {
            Button("OK", role: .cancel) { confirmation = nil }
        } message: {
            Text(confirmation.map(confirmationMessage) ?? "")
        }
    }

    private var selectableAssets: [RanchAsset] {
        store.assets
            .filter { !$0.isPseudo }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    private var eligibleAssetIDs: Set<UUID> {
        Set(selectableAssets.map(\.id))
    }

    private var hasEligibleAsset: Bool {
        draft.assetID.map(eligibleAssetIDs.contains) ?? false
    }

    /// Every work request needs an asset and a due date: ask for whichever is missing, then submit.
    private func submitTapped() {
        if !draft.hasFrozenSubmission {
            if !hasEligibleAsset {
                isChoosingAsset = true
                return
            }
            if draft.dueChoice == nil {
                isAskingDueDate = true
                return
            }
        }
        Task { await submit() }
    }

    /// Runs after a prompt sheet has fully closed, so the next prompt can be presented.
    private func continueSubmitAfterPrompt() {
        guard submitAfterPrompt else { return }
        submitAfterPrompt = false
        submitTapped()
    }

    private func dueLabel(_ choice: WorkRequestDueChoice) -> String {
        let date = choice.dueDate(picked: draft.pickedDueDate)
        return "\(choice.label) · \(date.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day()))"
    }

    private func confirmationMessage(_ request: SubmittedWorkRequest) -> String {
        let base = "Request \(request.requestNumber) is \(request.intakeState)."
        guard let due = request.dueDate else {
            return base + " The server did not save the due date. It needs the PropertyManager update."
        }
        return base + " Due \(due)."
    }

    private var submitTitle: String {
        if isSubmitting { return "Submitting…" }
        return draft.hasFrozenSubmission ? "Retry work request" : "Submit work request"
    }

    @ViewBuilder
    private func reviewControls(_ review: WorkRequestDraftReview) -> some View {
        if let area = review.areaText {
            LabeledContent("Suggested area", value: area)
            Button("Apply area") {
                if let message = assistant.applyArea(report: draft.description, to: &draft) {
                    assistantStatus(message)
                }
            }
            .accessibilityLabel("Apply suggested area")
        }
        assetSuggestion(review)
        ForEach(Array(review.materials.enumerated()), id: \.offset) { index, material in
            VStack(alignment: .leading, spacing: 6) {
                Text(material.name)
                Text(material.sourceExcerpt)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                if material.quantityText == nil {
                    TextField("Quantity", text: quantityBinding(index))
                        .keyboardType(.decimalPad)
                        .accessibilityLabel("Quantity for \(material.name)")
                } else {
                    Text("Quantity \(material.quantityText ?? "") \(material.unit)")
                }
                Button("Apply \(material.name)") { applyMaterial(index) }
                    .accessibilityLabel("Apply \(material.name)")
            }
        }
        ForEach(Array(review.reviewNotes.enumerated()), id: \.offset) { _, note in
            Text(note)
                .font(.footnote)
        }
    }

    @ViewBuilder
    private func assetSuggestion(_ review: WorkRequestDraftReview) -> some View {
        switch AssetMentionMatcher.match(
            mention: review.assetMention,
            assets: selectableAssets.map { NamedAsset(id: $0.id, name: $0.name) }
        ) {
        case .notSuggested:
            EmptyView()
        case .noMatch:
            Text("No loaded asset matches “\(review.assetMention ?? "")”. Choose the asset yourself.")
        case .unique(let asset):
            Button("Use asset \(asset.name)") { draft.assetID = asset.id }
                .accessibilityLabel("Use asset \(asset.name)")
        case .ambiguous(let assets):
            Text("More than one asset matches. Choose the asset yourself: \(assets.map(\.name).joined(separator: ", ")).")
        }
    }

    private func quantityBinding(_ index: Int) -> Binding<String> {
        Binding(
            get: { quantityEdits[index, default: ""] },
            set: { quantityEdits[index] = $0 }
        )
    }

    private func applyMaterial(_ index: Int) {
        switch assistant.preparedMaterial(
            report: draft.description,
            index: index,
            quantityOverride: quantityEdits[index]
        ) {
        case .ready(let material):
            draft.materials.append(material)
        case .rejected(let message):
            store.errorMessage = message
        }
    }

    private func assistantStatus(_ message: String) {
        store.errorMessage = message
    }

    private func insertTranscript() {
        let addition = dictation.transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !addition.isEmpty else { return }
        if draft.description.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            draft.description = addition
        } else {
            draft.description += "\n\(addition)"
        }
    }

    private func submit() async {
        isSubmitting = true
        defer { isSubmitting = false }
        let validAssetIDs = eligibleAssetIDs
        do {
            if !draft.hasFrozenSubmission {
                // Check the draft before uploading photos, so an incomplete draft uploads nothing.
                _ = try draft.payload(validAssetIDs: validAssetIDs)
                draft.attachmentIDs = try await store.uploadWorkRequestPhotos(
                    photos,
                    existingAttachmentIDs: draft.attachmentIDs,
                    idempotencyKey: draft.idempotencyKey
                )
            }
            let (payload, idempotencyKey) = try draft.beginSubmissionAttempt(validAssetIDs: validAssetIDs)
            do {
                confirmation = try await store.submitWorkRequest(payload, idempotencyKey: idempotencyKey)
            } catch {
                draft.recordSubmissionFailure(error)
                throw error
            }
            draft.resetAfterSuccessfulSubmission()
            photoItems = []
            photos = []
        } catch {
            store.errorMessage = error.localizedDescription
        }
    }
}

/// Asks for a specific due date. Shown from the due-date prompt's "Pick a date…".
private struct WorkRequestDueDatePrompt: View {
    @Binding var date: Date
    let onSubmit: () -> Void
    let onCancel: () -> Void

    var body: some View {
        NavigationStack {
            Form {
                DatePicker(
                    "Due date",
                    selection: $date,
                    in: WorkRequestDueChoice.allowedRange(),
                    displayedComponents: .date
                )
                .datePickerStyle(.graphical)
            }
            .navigationTitle("Due date")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { onCancel() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Submit") { onSubmit() }
                }
            }
        }
        .presentationDetents([.large])
    }
}

/// Asks which asset a work request is for. Shown when Submit is tapped with no asset chosen.
private struct WorkRequestAssetPrompt: View {
    let assets: [RanchAsset]
    let onChoose: (RanchAsset) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var searchText = ""

    private var matches: [RanchAsset] {
        let words = TaskSearch.words(in: searchText)
        guard !words.isEmpty else { return assets }
        return assets.filter { asset in
            words.allSatisfy { asset.name.localizedCaseInsensitiveContains($0) }
        }
    }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach(matches) { asset in
                        Button(asset.name) { onChoose(asset) }
                            .accessibilityHint("Assigns this asset and submits the work request")
                    }
                } header: {
                    Text("Every work request needs an asset. Choose the one this work is for, and the request is submitted.")
                        .textCase(nil)
                }
            }
            .overlay {
                if assets.isEmpty {
                    ContentUnavailableView(
                        "No assets loaded",
                        systemImage: "shippingbox",
                        description: Text("Refresh assets, then submit again.")
                    )
                } else if matches.isEmpty {
                    ContentUnavailableView.search(text: searchText)
                }
            }
            .searchable(text: $searchText, prompt: "Search assets")
            .navigationTitle("Asset required")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
            }
        }
    }
}

private extension Array {
    func asyncCompactMap<T>(_ transform: (Element) async -> T?) async -> [T] {
        var results: [T] = []
        for element in self {
            if let value = await transform(element) { results.append(value) }
        }
        return results
    }
}
