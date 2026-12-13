// 把 render.mjs 輸出的 JPEG 序列編成 H.264 MP4，並可另外輸出 GIF。
// swiftc -O encode.swift -o encode
// ./encode <frames 資料夾> <輸出.mp4> [fps] [--gif 輸出.gif 開始秒 結束秒 寬度 gif-fps]
import AVFoundation
import AppKit
import ImageIO
import UniformTypeIdentifiers

let a = CommandLine.arguments
guard a.count >= 3 else { print("用法：encode <frames> <out.mp4> [fps] [--gif out.gif start end width fps]"); exit(1) }
let dir = URL(fileURLWithPath: a[1]), out = URL(fileURLWithPath: a[2])
let fps = a.count > 3 && !a[3].hasPrefix("--") ? Int32(a[3])! : 30
let frames = try FileManager.default.contentsOfDirectory(atPath: dir.path).filter { $0.hasSuffix(".jpg") }.sorted()
guard let first = NSImage(contentsOf: dir.appendingPathComponent(frames[0]))?.cgImage(forProposedRect: nil, context: nil, hints: nil) else { exit(1) }
let W = first.width, H = first.height

func cg(_ name: String) -> CGImage? {
    guard let src = CGImageSourceCreateWithURL(dir.appendingPathComponent(name) as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(src, 0, nil)
}

// ---- MP4 ----
try? FileManager.default.removeItem(at: out)
let writer = try AVAssetWriter(outputURL: out, fileType: .mp4)
let input = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: W, AVVideoHeightKey: H,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 5_000_000, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
                                      AVVideoMaxKeyFrameIntervalKey: Int(fps) * 2],
    AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
                                AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
                                AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2],
])
input.expectsMediaDataInRealTime = false
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H])
writer.add(input)
writer.startWriting()
writer.startSession(atSourceTime: .zero)
let space = CGColorSpace(name: CGColorSpace.sRGB)!
for (i, f) in frames.enumerated() {
    guard let img = cg(f) else { continue }
    while !input.isReadyForMoreMediaData { usleep(2000) }
    var pb: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(nil, adaptor.pixelBufferPool!, &pb)
    guard let buf = pb else { continue }
    CVPixelBufferLockBaseAddress(buf, [])
    let ctx = CGContext(data: CVPixelBufferGetBaseAddress(buf), width: W, height: H, bitsPerComponent: 8,
                        bytesPerRow: CVPixelBufferGetBytesPerRow(buf), space: space,
                        bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
    ctx.draw(img, in: CGRect(x: 0, y: 0, width: W, height: H))
    CVPixelBufferUnlockBaseAddress(buf, [])
    adaptor.append(buf, withPresentationTime: CMTime(value: Int64(i), timescale: fps))
    if i % 300 == 0 { print("mp4 \(i)/\(frames.count)") }
}
input.markAsFinished()
let sem = DispatchSemaphore(value: 0)
writer.finishWriting { sem.signal() }
sem.wait()
print("MP4：\(out.path)  \(writer.status == .completed ? "ok" : "失敗 \(String(describing: writer.error))")")

// ---- GIF ----
if let g = a.firstIndex(of: "--gif"), g + 5 < a.count {
    let gifURL = URL(fileURLWithPath: a[g + 1])
    let start = Double(a[g + 2])!, end = Double(a[g + 3])!, gw = Int(a[g + 4])!, gfps = Double(a[g + 5])!
    let gh = gw * H / W
    let picks = stride(from: start, to: end, by: 1 / gfps).map { Int(($0 * Double(fps)).rounded()) }.filter { $0 < frames.count }
    let dest = CGImageDestinationCreateWithURL(gifURL as CFURL, UTType.gif.identifier as CFString, picks.count, nil)!
    CGImageDestinationSetProperties(dest, [kCGImagePropertyGIFDictionary: [kCGImagePropertyGIFLoopCount: 0]] as CFDictionary)
    let frameProps = [kCGImagePropertyGIFDictionary: [kCGImagePropertyGIFDelayTime: 1 / gfps, kCGImagePropertyGIFUnclampedDelayTime: 1 / gfps]] as CFDictionary
    for p in picks {
        guard let img = cg(frames[p]) else { continue }
        let ctx = CGContext(data: nil, width: gw, height: gh, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        ctx.interpolationQuality = .high
        ctx.draw(img, in: CGRect(x: 0, y: 0, width: gw, height: gh))
        CGImageDestinationAddImage(dest, ctx.makeImage()!, frameProps)
    }
    CGImageDestinationFinalize(dest)
    print("GIF：\(gifURL.path)  \(picks.count) 格")
}
