import AppKit
import CoreGraphics
import Foundation

let outPath = CommandLine.arguments[1]
let size = 1024
let fSize = CGFloat(size)

let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: size,
    pixelsHigh: size,
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
)!

NSGraphicsContext.saveGraphicsState()
let nsCtx = NSGraphicsContext(bitmapImageRep: rep)!
NSGraphicsContext.current = nsCtx
let ctx = nsCtx.cgContext
ctx.setAllowsAntialiasing(true)
ctx.setShouldAntialias(true)

let cs = CGColorSpaceCreateDeviceRGB()

// 1. macOS squircle base (deep matte obsidian)
let inset: CGFloat = 92
let cardRect = CGRect(x: inset, y: inset, width: fSize - inset * 2, height: fSize - inset * 2)
let cornerRadius: CGFloat = 192
let cardPath = CGPath(roundedRect: cardRect, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)

// Subtle drop shadow
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 36, color: CGColor(colorSpace: cs, components: [0, 0, 0, 0.42])!)
ctx.addPath(cardPath)
ctx.setFillColor(CGColor(colorSpace: cs, components: [0.07, 0.08, 0.11, 1.0])!)
ctx.fillPath()
ctx.restoreGState()

// Clip to squircle for interior fill + subtle ambient glow
ctx.saveGState()
ctx.addPath(cardPath)
ctx.clip()

let bgGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        CGColor(colorSpace: cs, components: [0.125, 0.140, 0.180, 1.0])!,
        CGColor(colorSpace: cs, components: [0.065, 0.072, 0.098, 1.0])!,
    ] as CFArray,
    locations: [0.0, 1.0]
)!
ctx.drawLinearGradient(
    bgGrad,
    start: CGPoint(x: fSize * 0.5, y: cardRect.maxY),
    end: CGPoint(x: fSize * 0.5, y: cardRect.minY),
    options: []
)

// Soft warm ambient glow behind the emblem
let glowGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        CGColor(colorSpace: cs, components: [1.0, 0.42, 0.12, 0.22])!,
        CGColor(colorSpace: cs, components: [1.0, 0.42, 0.12, 0.0])!,
    ] as CFArray,
    locations: [0.0, 1.0]
)!
ctx.drawRadialGradient(
    glowGrad,
    startCenter: CGPoint(x: fSize * 0.52, y: fSize * 0.50),
    startRadius: 20,
    endCenter: CGPoint(x: fSize * 0.52, y: fSize * 0.50),
    endRadius: 340,
    options: []
)

// Hairline inner top rim light
ctx.addPath(cardPath)
ctx.setStrokeColor(CGColor(colorSpace: cs, components: [1.0, 1.0, 1.0, 0.12])!)
ctx.setLineWidth(8)
ctx.strokePath()
ctx.restoreGState()

// 2. Minimalist "Open" geometric ring (C-arc opening to the right, crisp white)
let center = CGPoint(x: fSize * 0.5, y: fSize * 0.5)
let ringRadius: CGFloat = 232
let ringWidth: CGFloat = 62
let gapHalfAngle: CGFloat = 38.0 * .pi / 180.0

let arcPath = CGMutablePath()
arcPath.addArc(
    center: center,
    radius: ringRadius,
    startAngle: gapHalfAngle,
    endAngle: 2.0 * .pi - gapHalfAngle,
    clockwise: false
)
let strokedArc = arcPath.copy(
    strokingWithWidth: ringWidth,
    lineCap: .round,
    lineJoin: .round,
    miterLimit: 10
)

ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -8), blur: 22, color: CGColor(colorSpace: cs, components: [0, 0, 0, 0.35])!)
ctx.addPath(strokedArc)
ctx.clip()
let ringGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        CGColor(colorSpace: cs, components: [1.0, 1.0, 1.0, 1.0])!,
        CGColor(colorSpace: cs, components: [0.82, 0.85, 0.91, 1.0])!,
    ] as CFArray,
    locations: [0.0, 1.0]
)!
ctx.drawLinearGradient(
    ringGrad,
    start: CGPoint(x: center.x, y: center.y + ringRadius + ringWidth),
    end: CGPoint(x: center.x, y: center.y - ringRadius - ringWidth),
    options: []
)
ctx.restoreGState()

// 3. Minimal rounded Play triangle ("Game") nestled inside the open ring
let triCX = center.x + 28
let triCY = center.y
let triR: CGFloat = 128

let p1 = CGPoint(x: triCX + triR, y: triCY) // Right tip
let p2 = CGPoint(x: triCX - triR * 0.68, y: triCY + triR * 0.86) // Top-left
let p3 = CGPoint(x: triCX - triR * 0.68, y: triCY - triR * 0.86) // Bottom-left

func roundedTrianglePath(_ a: CGPoint, _ b: CGPoint, _ c: CGPoint, radius: CGFloat) -> CGPath {
    let path = CGMutablePath()
    let midAB = CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2)
    path.move(to: midAB)
    path.addArc(tangent1End: b, tangent2End: c, radius: radius)
    path.addArc(tangent1End: c, tangent2End: a, radius: radius)
    path.addArc(tangent1End: a, tangent2End: b, radius: radius)
    path.closeSubpath()
    return path
}

let playPath = roundedTrianglePath(p1, p2, p3, radius: 28)

ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -8), blur: 26, color: CGColor(colorSpace: cs, components: [1.0, 0.32, 0.08, 0.45])!)
ctx.addPath(playPath)
ctx.clip()
let playGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        CGColor(colorSpace: cs, components: [1.00, 0.62, 0.16, 1.0])!,
        CGColor(colorSpace: cs, components: [0.98, 0.28, 0.16, 1.0])!,
    ] as CFArray,
    locations: [0.0, 1.0]
)!
ctx.drawLinearGradient(
    playGrad,
    start: CGPoint(x: triCX - triR, y: triCY + triR),
    end: CGPoint(x: triCX + triR, y: triCY - triR),
    options: []
)
ctx.restoreGState()

NSGraphicsContext.restoreGraphicsState()

let pngData = rep.representation(using: .png, properties: [:])!
try pngData.write(to: URL(fileURLWithPath: outPath))
