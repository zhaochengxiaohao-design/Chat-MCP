import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
let provider = CommandLine.arguments[1]
precondition(["chatgpt", "gemini"].contains(provider), "Unknown app for icon")
let gemini = provider == "gemini"

func color(_ rgb: UInt32, alpha: CGFloat = 1) -> CGColor {
    let red = CGFloat((rgb >> 16) & 255) / 255
    let green = CGFloat((rgb >> 8) & 255) / 255
    let blue = CGFloat(rgb & 255) / 255
    return CGColor(red: red, green: green, blue: blue, alpha: alpha)
}

func gradient(_ context: CGContext, mask: CGPath, from top: UInt32, to bottom: UInt32,
              start: CGPoint, end: CGPoint) {
    context.saveGState()
    context.addPath(mask)
    context.clip()
    let colors = [color(top), color(bottom)] as CFArray
    let paint = CGGradient(colorsSpace: colorSpace, colors: colors, locations: [0, 1])!
    context.drawLinearGradient(paint, start: start, end: end, options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
    context.restoreGState()
}

func draw(size: Int) -> CGImage {
    let context = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0,
                            space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let scale = CGFloat(size) / 1024
    context.scaleBy(x: scale, y: scale)
    let tile = CGPath(roundedRect: CGRect(x: 72, y: 78, width: 880, height: 880),
                      cornerWidth: 202, cornerHeight: 202, transform: nil)
    context.saveGState()
    context.setShadow(offset: CGSize(width: 0, height: -14), blur: 28, color: color(0x06192A, alpha: 0.38))
    context.setFillColor(color(0x164756))
    context.addPath(tile)
    context.fillPath()
    context.restoreGState()
    gradient(context, mask: tile, from: gemini ? 0x6264B1 : 0x27877C, to: gemini ? 0x272345 : 0x102D47,
             start: CGPoint(x: 280, y: 950), end: CGPoint(x: 800, y: 80))
    context.setStrokeColor(color(gemini ? 0xD9DBFF : 0xACF3E2, alpha: 0.36))
    context.setLineWidth(5)
    context.addPath(tile)
    context.strokePath()

    // The tab and the pale paper edge remain visible at Finder's smallest size.
    let back = CGMutablePath()
    back.move(to: CGPoint(x: 222, y: 375))
    back.addQuadCurve(to: CGPoint(x: 204, y: 413), control: CGPoint(x: 204, y: 386))
    back.addLine(to: CGPoint(x: 204, y: 704))
    back.addQuadCurve(to: CGPoint(x: 248, y: 750), control: CGPoint(x: 204, y: 750))
    back.addLine(to: CGPoint(x: 408, y: 750))
    back.addQuadCurve(to: CGPoint(x: 448, y: 732), control: CGPoint(x: 434, y: 750))
    back.addLine(to: CGPoint(x: 489, y: 685))
    back.addLine(to: CGPoint(x: 735, y: 685))
    back.addQuadCurve(to: CGPoint(x: 778, y: 642), control: CGPoint(x: 778, y: 685))
    back.addLine(to: CGPoint(x: 778, y: 375))
    back.closeSubpath()
    gradient(context, mask: back, from: gemini ? 0xDCD9FF : 0xCAF7DF, to: gemini ? 0x838CDD : 0x67BFAA,
             start: CGPoint(x: 280, y: 744), end: CGPoint(x: 625, y: 370))
    let paper = CGPath(roundedRect: CGRect(x: 270, y: 493, width: 454, height: 158),
                       cornerWidth: 25, cornerHeight: 25, transform: nil)
    context.setFillColor(color(gemini ? 0xF8F6FF : 0xF8FCEB))
    context.addPath(paper)
    context.fillPath()

    let front = CGMutablePath()
    front.move(to: CGPoint(x: 240, y: 571))
    front.addLine(to: CGPoint(x: 751, y: 571))
    front.addQuadCurve(to: CGPoint(x: 791, y: 523), control: CGPoint(x: 801, y: 571))
    front.addLine(to: CGPoint(x: 751, y: 346))
    front.addQuadCurve(to: CGPoint(x: 698, y: 309), control: CGPoint(x: 742, y: 309))
    front.addLine(to: CGPoint(x: 264, y: 309))
    front.addQuadCurve(to: CGPoint(x: 219, y: 350), control: CGPoint(x: 222, y: 309))
    front.addLine(to: CGPoint(x: 197, y: 518))
    front.addQuadCurve(to: CGPoint(x: 240, y: 571), control: CGPoint(x: 189, y: 571))
    front.closeSubpath()
    gradient(context, mask: front, from: gemini ? 0xE7E4FF : 0xD9FFEE, to: gemini ? 0xAAAFF1 : 0x82D9C0,
             start: CGPoint(x: 245, y: 574), end: CGPoint(x: 630, y: 309))

    let badge = CGRect(x: 623, y: 205, width: 221, height: 221)
    context.setFillColor(color(gemini ? 0x34305F : 0x153D50))
    context.fillEllipse(in: badge.insetBy(dx: -12, dy: -12))
    gradient(context, mask: CGPath(ellipseIn: badge, transform: nil), from: gemini ? 0xF9F6FF : 0xF5FFF3,
             to: gemini ? 0xDAD6FC : 0xBCEBD2,
             start: CGPoint(x: 702, y: 426), end: CGPoint(x: 773, y: 205))
    context.setStrokeColor(color(gemini ? 0x4B437D : 0x23604E))
    context.setLineWidth(20)
    context.setLineCap(.round)
    context.setLineJoin(.round)
    if gemini {
        context.strokeEllipse(in: CGRect(x: 683, y: 302, width: 71, height: 71))
        context.move(to: CGPoint(x: 744, y: 312))
        context.addLine(to: CGPoint(x: 782, y: 273))
    } else {
        context.move(to: CGPoint(x: 690, y: 316))
        context.addLine(to: CGPoint(x: 720, y: 286))
        context.addLine(to: CGPoint(x: 777, y: 345))
    }
    context.strokePath()
    return context.makeImage()!
}

let directory = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for density in [1, 2] {
        let suffix = density == 2 ? "@2x" : ""
        let file = directory.appendingPathComponent("icon_\(size)x\(size)\(suffix).png")
        let destination = CGImageDestinationCreateWithURL(file as CFURL, UTType.png.identifier as CFString, 1, nil)!
        CGImageDestinationAddImage(destination, draw(size: size * density), nil)
        precondition(CGImageDestinationFinalize(destination), "Could not write icon")
    }
}
