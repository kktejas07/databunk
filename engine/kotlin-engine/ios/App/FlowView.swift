// UNVERIFIED: not compiled or run. SwiftUI screens for the same flow as the Android app.
// Info.plist: NSPhotoLibraryUsageDescription, NSLocalNetworkUsageDescription, NSBonjourServices (if Bonjour is used).
import SwiftUI
import MigrationCore

@MainActor final class FlowModel: ObservableObject {
    enum Step { case signIn, role, pairSource, pairTarget, confirm, review, transfer }
    @Published var step = Step.signIn, message = "", pairingCode = "", confirmation = "", jobId = "", peerHost = "", status = "Idle"
    @Published var plan: [String: Int] = [:]; @Published var share: ShareResult?
    @Published var apiURL = "https://api.example.com/api", email = "", password = "", sharePin = true
    var client: ApiClient?; var deviceId = ""; var isSource = true; var sessionKey = Data(); var pairingId = ""
    private var keys = SessionKeyPair()

    func run(_ block: @escaping () async throws -> Void) { Task { do { try await block() } catch { message = "\(error)" } } }

    func signIn() { run { [self] in
        let c = ApiClient(base: URL(string: apiURL)!); try await c.login(email: email, password: password)
        deviceId = try await c.registerDevice(name: UIDevice.current.name, free: 0, total: 0); client = c; step = .role; message = "" } }

    func startAsOldPhone() { isSource = true; run { [self] in
        let p = try await client!.createPairing(sourceDeviceId: deviceId, publicKey: keys.publicKeyBase64); pairingCode = p.code; pairingId = p.id; step = .pairSource
        for _ in 0..<120 {                                         // wait up to 4 minutes for the new phone to claim the code
            let i = try await client!.getPairing(p.id); if i.expired { throw TransferError.gaveUp("code expired") }
            if i.status != "open", let theirs = i.targetPublicKey { finishPairing(theirs); return }
            try await Task.sleep(nanoseconds: 2_000_000_000) }
        throw TransferError.gaveUp("the other phone did not enter the code in time") } }

    func pairAsNewPhone() { isSource = false; run { [self] in
        let i = try await client!.claimPairing(code: pairingCode, targetDeviceId: deviceId, publicKey: keys.publicKeyBase64)
        pairingId = i.pairingId; guard let theirs = i.sourcePublicKey else { throw TransferError.rejected("no key from the other phone") }; finishPairing(theirs) } }

    private func finishPairing(_ theirs: String) {
        do { sessionKey = try keys.deriveSessionKey(peerPublicKeyBase64: theirs, pairingId: pairingId)
             confirmation = SessionKeyPair.confirmationCode(sessionKey: sessionKey); step = .confirm }
        catch { message = "Pairing failed: \(error)" } }

    func scanAndPlan() { run { [self] in
        let c = client!; jobId = try await c.createJob(source: deviceId, target: (try await c.getPairing(pairingId)).targetDeviceId ?? "", transport: "lan")
        var batch: [ManifestEntry] = []; var count = 0
        try await PhotoScanner().scan(allowNetwork: false) { a in
            batch.append(ManifestEntry(path: a.path, size: a.size, sha256: a.sha256, mime: nil, modified: a.modified)); count += 1
            if batch.count >= 200 { try await c.uploadManifest(jobId: jobId, entries: batch, final: false); batch = [] } }
        try await c.uploadManifest(jobId: jobId, entries: batch, final: true)
        message = "Scanned \(count) items."; plan = try await c.planSummary(jobId: jobId) } }
}

struct FlowView: View {
    @StateObject private var m = FlowModel()
    var body: some View {
        ScrollView { VStack(alignment: .leading, spacing: 10) {
            Text("Data migration").font(.title2)
            switch m.step {
            case .signIn:
                TextField("Backend API URL", text: $m.apiURL).textInputAutocapitalization(.never); TextField("Email", text: $m.email).textInputAutocapitalization(.never)
                SecureField("Password", text: $m.password); Button("Sign in") { m.signIn() }
            case .role:
                Text("Is this the old phone (files leave) or the new phone (files arrive)?")
                Button("Old phone") { m.startAsOldPhone() }; Button("New phone") { m.step = .pairTarget }
            case .pairSource: Text("Tell the new phone this code (valid 5 minutes): \(m.pairingCode)")
            case .pairTarget: TextField("Code shown on the old phone", text: $m.pairingCode).keyboardType(.numberPad); Button("Pair") { m.pairAsNewPhone() }
            case .confirm:
                Text("Check that BOTH phones show this number:").font(.headline); Text(m.confirmation).font(.system(size: 44, weight: .bold, design: .monospaced))
                Text("If the numbers differ, press No. Someone may be interfering.")
                HStack { Button("Yes, they match") { m.step = m.isSource ? .review : .transfer }; Button("No") { m.step = .role; m.message = "Pairing cancelled" } }
                if !m.isSource { TextField("Job id shown on the old phone", text: $m.jobId) }
            case .review:
                if m.jobId.isEmpty { Button("Scan photos and make a plan") { m.scanAndPlan() } }
                else {
                    Text("Plan").font(.headline)
                    ForEach(m.plan.sorted(by: { $0.key < $1.key }), id: \.key) { Text("\($0.key): \($0.value)") }
                    Text("Job id (type this on the new phone): \(m.jobId)")
                    Button("Approve plan and start") { m.run { try await m.client!.approveAndStart(jobId: m.jobId); m.step = .transfer } }
                }
            case .transfer:
                Text(m.status)   // TODO: start Sender (old phone) or TcpServer+Receiver (new phone) here and update m.status
                if m.isSource {
                    Button("Finish job and build report") { m.run { m.message = "Job " + (try await m.client!.finish(jobId: m.jobId)) } }
                    Toggle("Protect the link with a PIN (recommended)", isOn: $m.sharePin)
                    Button("Share report") { m.run { m.share = try await m.client!.createShare(jobId: m.jobId, days: 7, requirePin: m.sharePin) } }
                    if let s = m.share {
                        Text("Link (expires \(s.expiresAt.prefix(10))): \(s.link)").font(.footnote)
                        if let pin = s.pin { Text("PIN: \(pin)").font(.title3); Text("Shown once. Send the PIN by a different channel from the link.") }
                        ShareLink("Send link", item: URL(string: s.link)!)   // only the link is shared; the PIN stays on screen
                    }
                }
            }
            if !m.message.isEmpty { Text(m.message).foregroundStyle(.secondary) }
        }.padding() }
    }
}
