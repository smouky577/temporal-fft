package com.temporalfpt.app

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageFormat
import android.media.Image
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.net.Uri
import android.os.Build
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.max
import kotlin.math.roundToInt

data class RawFrame(val pixels: IntArray, val width: Int, val height: Int)

const val MAX_WIDTH = 480
// Fast and Spectrum: 10 seconds are plenty for vibrations of 2 Hz and more.
const val MAX_SECONDS = 10f
// The longest clip, for Slow and for Band with a low lower limit. 60 seconds at 30 fps took
// too long on the Huawei test phone; 30 seconds is still a bearable wait.
// No pieces in time: the whole clip goes through the filter as one timeline (from a file,
// in strips of rows), so there are no seams to hide.
const val LONG_SECONDS = 30f
// Slow reads at most this many frames a second. Its cutoff is at most 12 Hz and 30 fps show
// up to 15 Hz, so a 60 fps clip loses nothing and needs half the room and half the time.
const val SLOW_FPS = 30f
// Highest gain for Slow on gray. Slow already removes the camera noise, so it takes far more
// than Fast; 10x and up needs the phone on a stand, or the shaking hand is amplified too.
const val SLOW_GAIN_MAX = 20f
// Room left free in cache besides the two frame files, so the phone does not run out.
const val SPARE_BYTES = 200L shl 20

/**
 * Seconds of the clip to filter. Slow: the Time slider. Band: five periods of the lower limit,
 * at least 10 seconds. The other modes: 10 seconds.
 *
 * Why five periods: the FFT treats the clip as a loop, so its start and end bleed into each
 * other for about one period. With five periods most of the clip stays clean. It also sets
 * the frequency step (1 / seconds): 10 seconds tell 0.1 Hz apart.
 */
fun clipSeconds(mode: Int, slowSeconds: Float, low: Float): Float = when (mode) {
    1 -> slowSeconds.roundToInt().toFloat().coerceIn(5f, LONG_SECONDS)
    2 -> kotlin.math.ceil(5f / low.coerceAtLeast(0.01f)).coerceIn(MAX_SECONDS, LONG_SECONDS)
    else -> MAX_SECONDS
}

// Frames per second of a saved spectrum. Same value as SPECTRUM_FPS in temporal.py.
const val SPECTRUM_FPS = 10f

private fun yuvToArgb(y: Int, u: Int, v: Int): Int {
    val c = y - 16
    val d = u - 128
    val e = v - 128
    val r = ((298 * c + 409 * e + 128) shr 8).coerceIn(0, 255)
    val g = ((298 * c - 100 * d - 208 * e + 128) shr 8).coerceIn(0, 255)
    val b = ((298 * c + 516 * d + 128) shr 8).coerceIn(0, 255)
    return (0xFF shl 24) or (r shl 16) or (g shl 8) or b
}

fun yuvImageToArgb(image: Image, maxEdge: Int): RawFrame? {
    if (image.planes.size < 3) return null
    val width = image.width
    val height = image.height
    val longSide = max(width, height)
    val step = max(1, (longSide + maxEdge - 1) / maxEdge)
    var outW = width / step
    var outH = height / step
    outW -= outW % 2
    outH -= outH % 2
    if (outW < 2 || outH < 2) return null
    val yPlane = image.planes[0]
    val uPlane = image.planes[1]
    val vPlane = image.planes[2]
    val yBuf = yPlane.buffer
    val uBuf = uPlane.buffer
    val vBuf = vPlane.buffer
    val yPos = yBuf.position()
    val uPos = uBuf.position()
    val vPos = vBuf.position()
    val out = IntArray(outW * outH)
    for (y in 0 until outH) {
        val sy = y * step
        val yBase = yPos + sy * yPlane.rowStride
        val uBase = uPos + (sy / 2) * uPlane.rowStride
        val vBase = vPos + (sy / 2) * vPlane.rowStride
        val row = y * outW
        for (x in 0 until outW) {
            val sx = x * step
            val yy = yBuf.get(yBase + sx * yPlane.pixelStride).toInt() and 0xFF
            val uu = uBuf.get(uBase + (sx / 2) * uPlane.pixelStride).toInt() and 0xFF
            val vv = vBuf.get(vBase + (sx / 2) * vPlane.pixelStride).toInt() and 0xFF
            out[row + x] = yuvToArgb(yy, uu, vv)
        }
    }
    return RawFrame(out, outW, outH)
}

fun rotateArgb(frame: RawFrame, degrees: Int): RawFrame {
    val turned = degrees % 360
    if (turned == 0) return frame
    val src = frame.pixels
    val width = frame.width
    val height = frame.height
    val out = IntArray(src.size)
    when (turned) {
        90 -> {
            for (y in 0 until height) {
                for (x in 0 until width) out[x * height + (height - 1 - y)] = src[y * width + x]
            }
            return RawFrame(out, height, width)
        }
        180 -> {
            for (i in src.indices) out[src.size - 1 - i] = src[i]
            return RawFrame(out, width, height)
        }
        270 -> {
            for (y in 0 until height) {
                for (x in 0 until width) out[(width - 1 - x) * height + y] = src[y * width + x]
            }
            return RawFrame(out, height, width)
        }
        else -> return frame
    }
}

fun scaleMaxWidth(frame: RawFrame, maxWidth: Int): RawFrame {
    var targetW = frame.width
    var targetH = frame.height
    if (frame.width > maxWidth) {
        targetW = maxWidth
        targetH = (frame.height * maxWidth / frame.width.toDouble() / 2.0).roundToInt() * 2
    }
    targetW -= targetW % 2
    targetH -= targetH % 2
    if (targetW < 2 || targetH < 2) return frame
    if (targetW == frame.width && targetH == frame.height) return frame
    val src = Bitmap.createBitmap(frame.pixels, frame.width, frame.height, Bitmap.Config.ARGB_8888)
    val scaled = Bitmap.createScaledBitmap(src, targetW, targetH, true)
    val out = IntArray(targetW * targetH)
    scaled.getPixels(out, 0, targetW, 0, 0, targetW, targetH)
    if (scaled !== src) scaled.recycle()
    src.recycle()
    return RawFrame(out, targetW, targetH)
}

fun fitFrame(frame: RawFrame, width: Int, height: Int): RawFrame {
    if (frame.width == width && frame.height == height) return frame
    return scaleTo(frame, width, height)
}

private fun scaleTo(frame: RawFrame, width: Int, height: Int): RawFrame {
    val src = Bitmap.createBitmap(frame.pixels, frame.width, frame.height, Bitmap.Config.ARGB_8888)
    val scaled = Bitmap.createScaledBitmap(src, width, height, true)
    val out = IntArray(width * height)
    scaled.getPixels(out, 0, width, 0, 0, width, height)
    if (scaled !== src) scaled.recycle()
    src.recycle()
    return RawFrame(out, width, height)
}

sealed class Decoded {
    data class Frame(val raw: RawFrame, val timeUs: Long) : Decoded()
    data object Pending : Decoded()
    data object End : Decoded()
}

class VideoDecoder(context: Context, uri: Uri) {
    private val extractor = MediaExtractor()
    private val pfd: ParcelFileDescriptor? = context.contentResolver.openFileDescriptor(uri, "r")
    private var decoder: MediaCodec? = null
    private var inputDone = false
    var fps = 30f
        private set
    var rotation = 0
        private set

    init {
        val descriptor = pfd?.fileDescriptor ?: error("Не мога да отворя клипа.")
        extractor.setDataSource(descriptor, 0, pfd?.statSize ?: Long.MAX_VALUE)
        var track = -1
        for (i in 0 until extractor.trackCount) {
            val format = extractor.getTrackFormat(i)
            val mime = format.getString(MediaFormat.KEY_MIME).orEmpty()
            if (mime.startsWith("video/")) {
                track = i
                break
            }
        }
        if (track < 0) error("В клипа няма видео.")
        extractor.selectTrack(track)
        val format = extractor.getTrackFormat(track)
        if (format.containsKey(MediaFormat.KEY_FRAME_RATE)) {
            fps = format.getInteger(MediaFormat.KEY_FRAME_RATE).toFloat().coerceIn(1f, 240f)
        }
        if (format.containsKey(MediaFormat.KEY_ROTATION)) {
            rotation = format.getInteger(MediaFormat.KEY_ROTATION)
        }
        val mime = format.getString(MediaFormat.KEY_MIME) ?: error("В клипа няма видео.")
        decoder = MediaCodec.createDecoderByType(mime).also {
            it.configure(format, null, null, 0)
            it.start()
        }
    }

    fun next(): Decoded {
        val codec = decoder ?: return Decoded.End
        val info = MediaCodec.BufferInfo()
        repeat(8) {
            if (!inputDone) {
                val inIndex = codec.dequeueInputBuffer(8_000)
                if (inIndex >= 0) {
                    val buffer = codec.getInputBuffer(inIndex)!!
                    val size = extractor.readSampleData(buffer, 0)
                    if (size < 0) {
                        codec.queueInputBuffer(inIndex, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                        inputDone = true
                    } else {
                        codec.queueInputBuffer(inIndex, 0, size, extractor.sampleTime, 0)
                        extractor.advance()
                    }
                }
            }
            val outIndex = codec.dequeueOutputBuffer(info, 8_000)
            if (outIndex >= 0) {
                val eos = info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0
                val image = codec.getOutputImage(outIndex)
                val frame = if (image != null) {
                    try {
                        yuvImageToArgb(image, MAX_WIDTH * 2)
                    } finally {
                        image.close()
                    }
                } else {
                    null
                }
                codec.releaseOutputBuffer(outIndex, false)
                if (frame != null) return Decoded.Frame(frame, info.presentationTimeUs)
                if (eos) return Decoded.End
            }
        }
        return if (inputDone) Decoded.End else Decoded.Pending
    }

    fun close() {
        try {
            decoder?.stop()
        } catch (_: Exception) {
        }
        decoder?.release()
        decoder = null
        extractor.release()
        pfd?.close()
    }
}

/**
 * Bits per second for the saved video. The same bits per frame as before at 30 fps,
 * so a 240 fps clip gets enough for every frame and does not jump at each key frame.
 */
internal fun bitRate(width: Int, height: Int, fps: Int): Int {
    val pixels = width.toLong() * height
    val perFrame = pixels * fps.coerceAtLeast(1) / 6
    return perFrame.coerceAtLeast(pixels * 5).coerceAtMost(12_000_000L).toInt()
}

/**
 * The sound track of the original clip, copied as it is (no decoding).
 * Copying keeps the quality and is fast. Fast, Slow and Band keep every frame at the clip's
 * own speed, so the original sound still fits the picture.
 * Samples from startUs on are moved to time 0, so they line up with the first saved frame.
 */
private class AudioSource(context: Context, uri: Uri, private val startUs: Long) {
    private val pfd: ParcelFileDescriptor? = try {
        context.contentResolver.openFileDescriptor(uri, "r")
    } catch (_: Exception) {
        null
    }
    private val extractor = MediaExtractor()
    var format: MediaFormat? = null
        private set
    private var buffer: ByteBuffer = ByteBuffer.allocate(1)
    private val info = MediaCodec.BufferInfo()
    private var done = false
    private var hasSample = false

    init {
        try {
            val file = pfd ?: error("no file")
            val descriptor = file.fileDescriptor
            extractor.setDataSource(descriptor, 0, file.statSize.takeIf { it > 0 } ?: Long.MAX_VALUE)
            for (i in 0 until extractor.trackCount) {
                val candidate = extractor.getTrackFormat(i)
                if (candidate.getString(MediaFormat.KEY_MIME).orEmpty().startsWith("audio/")) {
                    extractor.selectTrack(i)
                    extractor.seekTo(startUs, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
                    val size = if (candidate.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) {
                        candidate.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE)
                    } else {
                        0
                    }
                    buffer = ByteBuffer.allocate(size.coerceAtLeast(256 * 1024))
                    format = candidate
                    break
                }
            }
        } catch (_: Exception) {
            format = null
        }
    }

    /** Writes every sample earlier than untilUs (time in the saved video). */
    fun copyUntil(muxer: MediaMuxer, track: Int, untilUs: Long) {
        while (!done) {
            if (!hasSample) {
                buffer.clear()
                val size = extractor.readSampleData(buffer, 0)
                if (size < 0) {
                    done = true
                    return
                }
                val flags = if (extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0) {
                    MediaCodec.BUFFER_FLAG_KEY_FRAME
                } else {
                    0
                }
                info.set(0, size, extractor.sampleTime - startUs, flags)
                hasSample = true
            }
            if (info.presentationTimeUs >= untilUs) return
            if (info.presentationTimeUs >= 0) {
                buffer.position(0)
                buffer.limit(info.size)
                muxer.writeSampleData(track, buffer, info)
            }
            hasSample = false
            extractor.advance()
        }
    }

    fun close() {
        try {
            extractor.release()
        } catch (_: Exception) {
        }
        try {
            pfd?.close()
        } catch (_: Exception) {
        }
    }
}

/**
 * audioFrom: copy the sound of this clip, from audioStartUs on. Only for modes that keep
 * every frame at the clip's own speed (Fast, Slow, Band), otherwise the sound would not match.
 */
class Mp4Encoder(
    private val context: Context,
    private val width: Int,
    private val height: Int,
    fps: Float,
    private val audioFrom: Uri? = null,
    private val audioStartUs: Long = 0L,
) {
    private val exactFps = fps.coerceIn(1f, 240f)
    private val askedRate = fps.toInt().coerceIn(1, 240)
    private var frameRate = askedRate
    private var audio: AudioSource? = null
    private var audioTrack = -1
    private var encoder: MediaCodec? = null
    private var muxer: MediaMuxer? = null
    private var track = -1
    private var muxerStarted = false
    private var frameIndex = 0L
    private var colorFormat = MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar
    private val yuv = ByteArray(width * height * 3 / 2)
    var uri: Uri? = null
        private set
    private var descriptor: ParcelFileDescriptor? = null

    fun start() {
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, "temporal-${System.currentTimeMillis()}.mp4")
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            if (Build.VERSION.SDK_INT >= 29) {
                put(MediaStore.Video.Media.RELATIVE_PATH, "Movies/Temporal FFT")
                put(MediaStore.Video.Media.IS_PENDING, 1)
            }
        }
        val target = context.contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values)
            ?: error("Не мога да създам видеото.")
        uri = target
        val pfd = context.contentResolver.openFileDescriptor(target, "w") ?: error("Не мога да запиша видеото.")
        descriptor = pfd
        colorFormat = chooseColorFormat()
        frameRate = openCodec(frameRate)
        muxer = MediaMuxer(pfd.fileDescriptor, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        // A slower encoder than asked would stretch the picture, so no sound then.
        if (audioFrom != null && frameRate == askedRate) {
            val source = AudioSource(context, audioFrom, audioStartUs)
            if (source.format != null) audio = source else source.close()
        }
    }

    // The exact fps, not a whole number: 29.97 rounded to 29 made the video 0.3 s longer every
    // 10 seconds, which nobody saw without sound but puts the sound out of step.
    private fun frameTimeUs(index: Long): Long =
        if (frameRate == askedRate) (index * 1_000_000.0 / exactFps).toLong() else index * 1_000_000L / frameRate

    private fun copyAudio(untilUs: Long) {
        val source = audio ?: return
        if (audioTrack < 0 || !muxerStarted) return
        try {
            source.copyUntil(muxer!!, audioTrack, untilUs)
        } catch (_: Exception) {
            // Keep the picture even if the sound fails half way.
            source.close()
            audio = null
        }
    }

    private fun openCodec(rate: Int): Int {
        fun build(speed: Int): MediaCodec {
            val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            // A steady bit rate: with the default variable one the encoder starves a still
            // picture and every key frame shows as a small jump once a second.
            val steady = try {
                codec.codecInfo.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC)
                    .encoderCapabilities.isBitrateModeSupported(MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR)
            } catch (_: Exception) {
                false
            }
            fun format(cbr: Boolean) = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
                setInteger(MediaFormat.KEY_COLOR_FORMAT, colorFormat)
                setInteger(MediaFormat.KEY_BIT_RATE, bitRate(width, height, speed))
                setInteger(MediaFormat.KEY_FRAME_RATE, speed)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                if (cbr) setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR)
            }
            try {
                try {
                    codec.configure(format(steady), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                } catch (refused: Exception) {
                    if (!steady) throw refused
                    codec.reset()
                    codec.configure(format(false), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                }
                codec.start()
            } catch (failed: Throwable) {
                codec.release()
                throw failed
            }
            return codec
        }
        return try {
            encoder = build(rate)
            rate
        } catch (first: Throwable) {
            try {
                encoder?.release()
            } catch (_: Exception) {
            }
            encoder = null
            val slower = rate.coerceAtMost(60).coerceAtLeast(1)
            if (slower == rate) throw first
            encoder = build(slower)
            slower
        }
    }

    fun write(pixels: IntArray) {
        val codec = encoder ?: return
        var index = -1
        var spins = 0
        while (index < 0 && spins < 40) {
            drain(false)
            index = codec.dequeueInputBuffer(10_000)
            spins++
        }
        if (index < 0) error("Енкодерът не приема кадър.")
        val buffer = codec.getInputBuffer(index) ?: error("Енкодерът не приема кадър.")
        buffer.clear()
        writeYuv(pixels, buffer)
        val pts = frameTimeUs(frameIndex)
        frameIndex++
        codec.queueInputBuffer(index, 0, yuv.size, pts, 0)
        drain(false)
        copyAudio(pts)
    }

    fun stop(keep: Boolean) {
        val codec = encoder
        if (codec != null) {
            val index = codec.dequeueInputBuffer(10_000)
            if (index >= 0) {
                codec.queueInputBuffer(index, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
            }
            drain(true)
            try {
                codec.stop()
            } catch (_: Exception) {
            }
            codec.release()
        }
        encoder = null
        if (keep) copyAudio(frameTimeUs(frameIndex))
        audio?.close()
        audio = null
        try {
            if (muxerStarted) muxer?.stop()
        } catch (_: Exception) {
        }
        muxer?.release()
        muxer = null
        descriptor?.close()
        descriptor = null
        val target = uri
        if (target != null && Build.VERSION.SDK_INT >= 29) {
            if (keep) {
                val values = ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }
                context.contentResolver.update(target, values, null, null)
            } else {
                context.contentResolver.delete(target, null, null)
                uri = null
            }
        }
    }

    private fun writeYuv(pixels: IntArray, buffer: ByteBuffer) {
        val planar = colorFormat == MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Planar
        var yIndex = 0
        val uvStart = width * height
        var uv = uvStart
        val chroma = if (planar) width * height / 4 else 0
        for (j in 0 until height) {
            val row = j * width
            for (i in 0 until width) {
                val color = pixels[row + i]
                val r = (color shr 16) and 0xFF
                val g = (color shr 8) and 0xFF
                val b = color and 0xFF
                yuv[yIndex++] = (((66 * r + 129 * g + 25 * b + 128) shr 8) + 16).coerceIn(0, 255).toByte()
                if ((j and 1) == 0 && (i and 1) == 0) {
                    val u = (((-38 * r - 74 * g + 112 * b + 128) shr 8) + 128).coerceIn(0, 255)
                    val v = (((112 * r - 94 * g - 18 * b + 128) shr 8) + 128).coerceIn(0, 255)
                    if (planar) {
                        val sample = (j / 2) * (width / 2) + i / 2
                        yuv[uvStart + sample] = u.toByte()
                        yuv[uvStart + chroma + sample] = v.toByte()
                    } else {
                        yuv[uv++] = u.toByte()
                        yuv[uv++] = v.toByte()
                    }
                }
            }
        }
        buffer.put(yuv, 0, yuv.size)
    }

    private fun drain(end: Boolean) {
        val codec = encoder ?: return
        val info = MediaCodec.BufferInfo()
        var spins = 0
        while (spins < 40) {
            spins++
            val index = codec.dequeueOutputBuffer(info, if (end) 10_000 else 0)
            when {
                index == MediaCodec.INFO_TRY_AGAIN_LATER -> if (!end) return
                index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                    if (!muxerStarted) {
                        track = muxer!!.addTrack(codec.outputFormat)
                        val sound = audio?.format
                        if (sound != null) {
                            audioTrack = try {
                                muxer!!.addTrack(sound)
                            } catch (_: Exception) {
                                audio?.close()
                                audio = null
                                -1
                            }
                        }
                        muxer!!.start()
                        muxerStarted = true
                    }
                }
                index >= 0 -> {
                    val output = codec.getOutputBuffer(index)
                    if (output != null && info.size > 0 && muxerStarted &&
                        info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0
                    ) {
                        output.position(info.offset)
                        output.limit(info.offset + info.size)
                        muxer!!.writeSampleData(track, output, info)
                    }
                    val eos = info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0
                    codec.releaseOutputBuffer(index, false)
                    if (eos) return
                }
            }
        }
    }

    private fun chooseColorFormat(): Int {
        val semi = MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar
        val planar = MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Planar
        val infos = MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos
        val encoderInfo = infos.firstOrNull { info ->
            info.isEncoder && info.supportedTypes.any { it.equals(MediaFormat.MIMETYPE_VIDEO_AVC, true) }
        } ?: return semi
        val formats = encoderInfo.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).colorFormats.toSet()
        return when {
            semi in formats -> semi
            planar in formats -> planar
            else -> formats.firstOrNull() ?: semi
        }
    }
}

/** Decoded frames as plain R, G, B bytes, the layout NativeFilter.filterFiles reads. */
internal class RgbSink(val file: File, private val width: Int, private val height: Int) {
    private val out = BufferedOutputStream(FileOutputStream(file), 1 shl 16)
    private val bytes = ByteArray(width * height * 3)
    var count = 0
        private set

    fun append(pixels: IntArray) {
        var at = 0
        for (index in 0 until width * height) {
            val p = pixels[index]
            bytes[at] = (p shr 16).toByte()
            bytes[at + 1] = (p shr 8).toByte()
            bytes[at + 2] = p.toByte()
            at += 3
        }
        out.write(bytes)
        count++
    }

    fun close() {
        out.close()
    }
}

internal class FrameStore(val file: File, private val width: Int, private val height: Int, frames: Int = 0) {
    private val raf = RandomAccessFile(file, "rw")
    private val bytes = width * height * 4
    private val buf = ByteBuffer.allocate(bytes).order(ByteOrder.LITTLE_ENDIAN)
    var count = frames
        private set

    fun append(pixels: IntArray) {
        buf.clear()
        buf.asIntBuffer().put(pixels, 0, width * height)
        raf.seek(count.toLong() * bytes)
        raf.write(buf.array(), 0, bytes)
        count++
    }

    fun read(index: Int, dest: IntArray): Boolean {
        if (index < 0 || index >= count || dest.size < width * height) return false
        raf.seek(index.toLong() * bytes)
        raf.readFully(buf.array(), 0, bytes)
        buf.clear()
        buf.asIntBuffer().get(dest, 0, width * height)
        return true
    }

    fun close() {
        try {
            raf.close()
        } catch (_: Exception) {
        }
    }
}
