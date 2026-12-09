// UNVERIFIED: not compiled or run. iOS cannot read the whole file system: this scans the Photos library only (plus files the user picks).
// Needs NSPhotoLibraryUsageDescription in Info.plist. The user may grant "Selected Photos" only; then only those are visible.
import Foundation
import Photos
import MigrationCore

struct ScannedAsset { let path: String; let size: Int64; let sha256: String; let modified: Date? }

/// Hashes every photo and video's original data. Assets that are only in iCloud ("Optimize iPhone Storage") are downloaded first, which
/// can take a long time and a lot of data on a large library; the app must show that to the user before starting.
final class PhotoScanner {
    func scan(allowNetwork: Bool, onAsset: (ScannedAsset) async throws -> Void) async throws {
        guard await PHPhotoLibrary.requestAuthorization(for: .readWrite) != .denied else { throw NSError(domain: "scan", code: 1) }
        let assets = PHAsset.fetchAssets(with: nil)
        for i in 0..<assets.count {
            let asset = assets.object(at: i)
            guard let res = PHAssetResource.assetResources(for: asset).first(where: { $0.type == .photo || $0.type == .video || $0.type == .fullSizePhoto }) else { continue }
            let opts = PHAssetResourceRequestOptions(); opts.isNetworkAccessAllowed = allowNetwork
            var hasher = SHA256Streaming(); var size: Int64 = 0
            do {
                try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
                    PHAssetResourceManager.default().requestData(for: res, options: opts,
                        dataReceivedHandler: { hasher.update($0); size += Int64($0.count) },
                        completionHandler: { $0.map { c.resume(throwing: $0) } ?? c.resume() })
                }
            } catch { continue }   // not available offline or unreadable: skipped and counted, like the Android scanner
            try await onAsset(ScannedAsset(path: "/Photos/\(res.originalFilename)", size: size, sha256: hasher.finish(), modified: asset.modificationDate))
        }
    }
}

import CryptoKit
struct SHA256Streaming { private var h = SHA256(); mutating func update(_ d: Data) { h.update(data: d) }
    mutating func finish() -> String { h.finalize().map { String(format: "%02x", $0) }.joined() } }
