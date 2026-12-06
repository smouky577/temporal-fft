package com.temporalfpt.app

import android.app.ActivityManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.media.MediaPlayer
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.TextButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RangeSlider
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlin.math.roundToInt

private val Bg = Color(0xFF10120F)
private val Panel = Color(0xFF242824)
private val Accent = Color(0xFFD6F25C)
private val Ink = Color(0xFF16180F)
private val Muted = Color(0xFF9AA194)

private fun modeLabel(id: Int): String = when (id) {
    0 -> tr("Бързи", "Fast")
    1 -> tr("Бавни", "Slow")
    2 -> tr("Лента", "Band")
    else -> tr("Спектър", "Spectrum")
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(background = Bg, primary = Accent)) {
                FftScreen(
                    onBusy = { busy ->
                        if (busy) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                        else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    },
                )
            }
        }
    }
}

class FftSession(private val context: android.content.Context) {
    private val executor = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "temporal-fft").apply { isDaemon = true }
    }
    private val main = Handler(Looper.getMainLooper())
    private val gate = ReentrantLock()
    @Volatile var cancel = false
    @Volatile private var closed = false
    private var ready = false
    private var store: FrameStore? = null
    var width = 0
    var height = 0
    var outFrames = 0
    var fps = 30f
    // Where the preview takes its sound from: the original clip, from audioStartUs on.
    // Null for Spectrum, whose frames are frequencies and not moments in time.
    @Volatile var audioUri: Uri? = null
    @Volatile var audioStartUs = 0L

    fun start(
        uri: Uri,
        mode: Int,
        cutoff: Float,
        low: Float,
        high: Float,
        gain: Float,
        look: Int,
        seconds: Float,
        onProgress: (Float, Float) -> Unit,
        onReady: (Int, Int, Int) -> Unit,
        onDone: (String) -> Unit,
        onError: (String) -> Unit,
    ) {
        cancel = false
        executor.execute {
            var decoder: VideoDecoder? = null
            var encoder: Mp4Encoder? = null
            var sink: RgbSink? = null
            var preview: FrameStore? = null
            var accepted = false
            val sourceFile = File(context.cacheDir, "temporal-fft-source.raw")
            val outFile = File(context.cacheDir, "temporal-fft-preview.raw")
            try {
                val check = NativeFilter.selfTest()
                if (check != 0) error(tr("Проверката на сметката не мина ($check).", "The check failed ($check)."))
                dropPreview(true)
                audioUri = null
                decoder = VideoDecoder(context, uri)
                val metaFps = decoder.fps
                // Slow keeps at most 30 frames a second: its cutoff is at most 12 Hz, and half
                // the frames of a 60 fps clip need half the room and half the time.
                val keepEveryUs = if (mode == 1 && metaFps > 55f) (1_000_000f / SLOW_FPS).toLong() else 0L
                val readFps = if (keepEveryUs > 0) SLOW_FPS else metaFps
                var limitSec = seconds.coerceIn(1f, LONG_SECONDS)
                var shortened = false
                var tenUs = (limitSec * 1_000_000f).toLong()
                var nextKeepUs = 0L
                var streak = 0
                var frameW = 0
                var frameH = 0
                var readCount = 0
                var firstUs = Long.MIN_VALUE
                var lastUs = 0L
                fun coveredSec(): Float {
                    val span = lastUs - firstUs
                    val seconds = if (readCount > 1 && span > 0) span / 1_000_000f else readCount / metaFps
                    return seconds.coerceIn(0f, limitSec)
                }
                fun nextPiece(): Decoded {
                    while (!cancel) {
                        when (val item = decoder!!.next()) {
                            is Decoded.Pending -> {
                                streak++
                                if (streak > 80) error(tr("Клипът спря да се чете.", "The clip stopped reading."))
                            }
                            else -> {
                                streak = 0
                                return item
                            }
                        }
                    }
                    return Decoded.End
                }
                fun takeFrame(item: Decoded.Frame): Boolean {
                    if (firstUs == Long.MIN_VALUE) firstUs = item.timeUs
                    val elapsed = item.timeUs - firstUs
                    if (readCount > 0 && elapsed >= tenUs) return false
                    if (readCount > 0 && elapsed <= 0 && readCount >= (readFps * limitSec).roundToInt().coerceAtLeast(4)) return false
                    if (keepEveryUs > 0 && readCount > 0) {
                        if (elapsed < nextKeepUs - keepEveryUs / 4) return true
                    }
                    nextKeepUs += keepEveryUs
                    var frame = scaleMaxWidth(rotateArgb(item.raw, decoder!!.rotation), MAX_WIDTH)
                    if (frameW == 0) {
                        frameW = frame.width
                        frameH = frame.height
                        if (sourceFile.exists()) sourceFile.delete()
                        // The source (3 bytes a pixel) and the result (4 bytes) both live in cache.
                        // Check before reading: running out of room half way loses the whole wait.
                        val perSecond = frameW.toLong() * frameH * 7L * readFps.coerceAtLeast(1f).toLong()
                        val room = context.cacheDir.usableSpace - SPARE_BYTES
                        val fits = if (perSecond > 0) room.toFloat() / perSecond else 0f
                        if (fits < 3f) {
                            error(tr("Няма място в паметта на телефона.", "Not enough storage on the phone."))
                        }
                        if (fits < limitSec) {
                            limitSec = kotlin.math.floor(fits)
                            tenUs = (limitSec * 1_000_000f).toLong()
                            shortened = true
                        }
                        sink = RgbSink(sourceFile, frameW, frameH)
                    } else if (frame.width != frameW || frame.height != frameH) {
                        frame = fitFrame(frame, frameW, frameH)
                    }
                    sink!!.append(frame.pixels)
                    readCount++
                    lastUs = item.timeUs
                    val fraction = if (elapsed > 0) 0.55f * elapsed / tenUs else 0.55f * readCount / (readFps * limitSec)
                    main.post { onProgress(fraction.coerceIn(0f, 0.55f), coveredSec()) }
                    return true
                }
                // Read the first seconds to a file. The filter then sees all of them at once.
                reading@ while (!cancel) {
                    when (val item = nextPiece()) {
                        is Decoded.Frame -> if (!takeFrame(item)) break@reading
                        is Decoded.End -> break@reading
                        is Decoded.Pending -> Unit
                    }
                }
                val frames = sink?.count ?: 0
                sink?.close()
                sink = null
                decoder.close()
                decoder = null
                if (cancel) {
                    main.post { onDone(tr("Спряно.", "Stopped.")) }
                    return@execute
                }
                if (frames < 4) error(tr("Твърде малко кадри.", "Too few frames."))
                val span = lastUs - firstUs
                val clipFps = if (readCount > 1 && span > 0) {
                    ((readCount - 1) * 1_000_000f / span).coerceIn(1f, 240f)
                } else {
                    metaFps
                }
                if (outFile.exists()) outFile.delete()
                val produced = NativeFilter.filterFiles(
                    sourceFile.absolutePath,
                    outFile.absolutePath,
                    frameW,
                    frameH,
                    frames,
                    clipFps,
                    mode,
                    cutoff,
                    low,
                    high,
                    gain,
                    look,
                    filterBudget(),
                ) { done, total ->
                    if (total > 0) {
                        val fraction = 0.55f + 0.25f * done / total
                        main.post { onProgress(fraction.coerceIn(0.55f, 0.8f), coveredSec()) }
                    }
                    cancel
                }
                sourceFile.delete()
                if (cancel || produced == -5) {
                    main.post { onDone(tr("Спряно.", "Stopped.")) }
                    return@execute
                }
                if (produced < 1) {
                    error(
                        when (produced) {
                            -2 -> tr("Няма достатъчно памет за този клип.", "Not enough memory for this clip.")
                            -3 -> tr("Твърде малко кадри.", "Too few frames.")
                            -6 -> tr("Няма място за временните файлове.", "Not enough storage for the temporary files.")
                            else -> tr("Филтърът спря с код $produced.", "The filter stopped with code $produced.")
                        },
                    )
                }
                val saved = FrameStore(outFile, frameW, frameH, produced)
                // Spectrum frames are frequencies, not moments: play them at a steady pace.
                val outFps = if (mode == 3) SPECTRUM_FPS else clipFps
                preview = saved
                gate.withLock {
                    if (closed) return@withLock
                    width = frameW
                    height = frameH
                    outFrames = saved.count
                    fps = outFps
                    audioUri = if (mode == 3) null else uri
                    audioStartUs = firstUs.coerceAtLeast(0L)
                    store = saved
                    preview = null
                    ready = true
                    accepted = true
                }
                if (!accepted) {
                    main.post { onDone(tr("Спряно.", "Stopped.")) }
                    return@execute
                }
                val shown = saved.count
                main.post { onReady(shown, frameW, frameH) }
                val pixels = IntArray(frameW * frameH)
                // Spectrum frames are not moments in time, so only the other modes get the sound.
                val writer = if (mode == 3) {
                    Mp4Encoder(context, frameW, frameH, outFps)
                } else {
                    Mp4Encoder(context, frameW, frameH, outFps, uri, firstUs.coerceAtLeast(0L))
                }
                encoder = writer
                writer.start()
                for (index in 0 until shown) {
                    if (cancel) break
                    if (!saved.read(index, pixels)) error(tr("Грешка", "Error"))
                    writer.write(pixels)
                    val fraction = 0.8f + 0.2f * (index + 1) / shown
                    main.post { onProgress(fraction, coveredSec()) }
                }
                val keep = !cancel
                writer.stop(keep)
                encoder = null
                if (!keep) {
                    main.post { onDone(tr("Спряно.", "Stopped.")) }
                } else {
                    val seconds = coveredSec()
                    main.post {
                        onDone(
                            tr(
                                "Готово · ${"%.1f".format(seconds)} сек" + if (shortened) " · място само за толкова" else "",
                                "Done · ${"%.1f".format(seconds)} sec" + if (shortened) " · room for no more" else "",
                            ),
                        )
                    }
                }
            } catch (exc: Throwable) {
                val message = if (exc is OutOfMemoryError) {
                    tr("Няма достатъчно памет за този клип.", "Not enough memory for this clip.")
                } else {
                    exc.message ?: tr("Грешка", "Error")
                }
                main.post { onError(message) }
            } finally {
                decoder?.close()
                if (encoder != null) {
                    try {
                        encoder.stop(false)
                    } catch (_: Exception) {
                    }
                }
                try {
                    sink?.close()
                } catch (_: Exception) {
                }
                sourceFile.delete()
                val leftover = preview
                preview = null
                leftover?.close()
                if (!accepted) outFile.delete()
                gate.withLock {
                    if (closed) dropPreview(true)
                }
            }
        }
    }

    fun bitmap(index: Int): Bitmap? {
        gate.withLock {
            val saved = store
            if (!ready || saved == null || index !in 0 until outFrames) return null
            val pixels = IntArray(width * height)
            if (!saved.read(index, pixels)) return null
            return Bitmap.createBitmap(pixels, width, height, Bitmap.Config.ARGB_8888)
        }
    }

    fun release() {
        cancel = true
        closed = true
        gate.withLock {
            ready = false
            dropPreview(true)
        }
        executor.shutdown()
    }

    private fun dropPreview(delete: Boolean) {
        val saved = store ?: return
        store = null
        saved.close()
        if (delete) saved.file.delete()
    }

    // Native memory for one band of rows. The filter halves it by itself if it still does not fit.
    private fun filterBudget(): Long {
        val manager = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
        val info = ActivityManager.MemoryInfo()
        manager?.getMemoryInfo(info)
        return (info.availMem / 8).coerceIn(16L shl 20, 96L shl 20)
    }
}

@Composable
private fun FftScreen(onBusy: (Boolean) -> Unit) {
    val context = LocalContext.current
    val session = remember { FftSession(context.applicationContext) }
    DisposableEffect(session) {
        onDispose { session.release() }
    }
    var about by remember { mutableStateOf(false) }
    var source by remember { mutableStateOf<Uri?>(null) }
    var sourceName by remember { mutableStateOf("") }
    var mode by remember { mutableIntStateOf(0) }
    var cutoff by remember { mutableFloatStateOf(2f) }
    var low by remember { mutableFloatStateOf(0.5f) }
    var high by remember { mutableFloatStateOf(3f) }
    var gain by remember { mutableFloatStateOf(3f) }
    var slowSeconds by remember { mutableFloatStateOf(MAX_SECONDS) }
    // Slow on gray has its own gain: the changes it shows are weak, so it goes up to 20x,
    // while Fast and Band stay at 0.5-8x where more only turns noise into snow.
    var slowGain by remember { mutableFloatStateOf(5f) }
    var look by remember { mutableIntStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf<Bitmap?>(null) }
    var frames by remember { mutableIntStateOf(0) }
    var frameIndex by remember { mutableIntStateOf(0) }
    var clipFps by remember { mutableFloatStateOf(30f) }
    var playing by remember { mutableStateOf(false) }
    var qrBig by remember { mutableStateOf(false) }
    var newVersion by remember { mutableStateOf<NewVersion?>(null) }
    LaunchedEffect(Unit) {
        newVersion = withContext(Dispatchers.IO) { findNewVersion(context.applicationContext) }
    }
    BackHandler(enabled = qrBig) { qrBig = false }
    val helpQr = remember(appEnglish) { helpQrBitmap(if (appEnglish) HELP_EN else HELP_BG, 4).asImageBitmap() }

    fun showFrame(index: Int) {
        val safe = index.coerceIn(0, (frames - 1).coerceAtLeast(0))
        val next = session.bitmap(safe) ?: return
        frameIndex = safe
        preview = next
    }

    val openVideo = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            source = uri
            sourceName = uri.lastPathSegment ?: tr("Клип", "Clip")
            status = ""
            frames = 0
            preview = null
        }
    }

    LaunchedEffect(playing, frames, clipFps) {
        if (!playing || frames < 2) return@LaunchedEffect
        // Follow the real clock: a 240 fps clip cannot show every frame, so some are skipped
        // and one second of the clip still lasts one second.
        val rate = clipFps.coerceAtLeast(1f)
        val startFrame = if (frameIndex >= frames - 1) 0 else frameIndex
        // The preview draws frames itself, so the sound comes from a separate player on the
        // original clip. It is started at the same frame and jumps back with the picture.
        val soundUri = session.audioUri
        val sound = if (soundUri == null) null else withContext(Dispatchers.IO) { openSound(context, soundUri) }
        val offsetMs = session.audioStartUs / 1000L
        fun soundAt(frame: Int) {
            val player = sound ?: return
            try {
                player.seekTo(offsetMs + (frame * 1000.0 / rate).toLong(), MediaPlayer.SEEK_CLOSEST)
                if (!player.isPlaying) player.start()
            } catch (_: Exception) {
            }
        }
        try {
            var baseFrame = startFrame
            var startNanos = System.nanoTime()
            soundAt(baseFrame)
            while (playing) {
                delay(16L)
                val elapsed = (System.nanoTime() - startNanos) / 1_000_000_000.0
                var target = baseFrame + (elapsed * rate).toLong()
                if (target >= frames) {
                    // Back to the start: the sound jumps back with the picture.
                    baseFrame = 0
                    startNanos = System.nanoTime()
                    target = 0
                    soundAt(0)
                }
                if (target.toInt() != frameIndex) showFrame(target.toInt())
            }
        } finally {
            try {
                sound?.stop()
            } catch (_: Exception) {
            }
            sound?.release()
        }
    }

    val scroll = rememberScrollState()
    Column(modifier = Modifier.fillMaxSize().background(Bg)) {
        Column(modifier = Modifier.padding(start = 16.dp, top = 4.dp, end = 16.dp, bottom = 4.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "Temporal FFT",
                    color = Accent,
                    fontWeight = FontWeight.Bold,
                    fontSize = 20.sp,
                    maxLines = 1,
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    LanguageFlag()
                    Text(
                        "by Dr. Baysinger",
                        color = Muted,
                        fontSize = 11.sp,
                        maxLines = 1,
                        modifier = Modifier
                            .padding(start = 6.dp)
                            .clickable { about = true },
                    )
                }
            }
            Text(
                tr("бързи   ·   бавни   ·   лента   ·   спектър", "fast   ·   slow   ·   band   ·   spectrum"),
                color = Muted,
                fontSize = 12.sp,
                lineHeight = 16.sp,
            )
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f)
                .background(Color.Black),
            contentAlignment = Alignment.Center,
        ) {
            val image = preview
            if (image != null && !image.isRecycled) {
                Image(
                    bitmap = image.asImageBitmap(),
                    contentDescription = "Резултат",
                    modifier = Modifier.fillMaxSize(),
                    contentScale = ContentScale.Fit,
                )
            } else {
                IntroText()
            }
            val empty = image == null || image.isRecycled
            if (empty && !qrBig) {
                Image(
                    bitmap = helpQr,
                    contentDescription = tr("QR с обяснение", "Help QR"),
                    filterQuality = FilterQuality.None,
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(10.dp)
                        .size(56.dp)
                        .clip(RoundedCornerShape(6.dp))
                        .clickable { qrBig = true },
                )
            }
            val update = newVersion
            if (empty && !qrBig && update != null) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .align(Alignment.BottomStart)
                        .padding(10.dp)
                        .clip(RoundedCornerShape(6.dp))
                        .clickable {
                            try {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(update.url)))
                            } catch (_: Exception) {
                            }
                        },
                ) {
                    UpdateArrow(
                        modifier = Modifier
                            .size(40.dp)
                            .background(Color(0x55000000), RoundedCornerShape(8.dp))
                            .padding(9.dp),
                    )
                    Text(
                        update.name,
                        color = Color.White.copy(alpha = 0.85f),
                        fontSize = 14.sp,
                        modifier = Modifier.padding(start = 8.dp, end = 4.dp),
                    )
                }
            }
            if (empty && qrBig) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .background(Color.Black)
                        .clickable { qrBig = false }
                        .padding(12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Image(
                        bitmap = helpQr,
                        contentDescription = tr("QR с обяснение", "Help QR"),
                        filterQuality = FilterQuality.None,
                        modifier = Modifier
                            .weight(1f, fill = false)
                            .aspectRatio(1f)
                            .clickable {
                                val ok = saveHelpQr(context, appEnglish)
                                Toast.makeText(
                                    context,
                                    if (ok) tr("Запазено в Pictures/Temporal FFT", "Saved to Pictures/Temporal FFT")
                                    else tr("Не можах да запазя снимката", "Could not save the picture"),
                                    Toast.LENGTH_SHORT,
                                ).show()
                                qrBig = false
                            },
                    )
                    Text(
                        tr("Цъкни още веднъж за снимка", "Tap again to save a picture"),
                        color = Color.White,
                        fontSize = 14.sp,
                        modifier = Modifier.padding(top = 10.dp),
                    )
                }
            }
        }
        if (frames > 0) {
            Column(modifier = Modifier.fillMaxWidth().padding(start = 16.dp, top = 6.dp, end = 16.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(clock(frameIndex, clipFps), color = Muted, fontSize = 12.sp)
                    Slider(
                        value = frameIndex.toFloat(),
                        onValueChange = { showFrame(it.roundToInt()) },
                        valueRange = 0f..(frames - 1).coerceAtLeast(0).toFloat(),
                        enabled = frames > 1 && !busy,
                        modifier = Modifier.weight(1f).padding(horizontal = 8.dp),
                    )
                    Text(clock(frames, clipFps), color = Muted, fontSize = 12.sp)
                }
                ActionButton(
                    if (playing) tr("Спри", "Stop") else tr("Пусни", "Play"),
                    if (playing) Accent else Panel,
                    if (playing) Ink else Color.White,
                    frames > 1 && !busy,
                    Modifier.fillMaxWidth(),
                ) { playing = !playing }
            }
        }
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(scroll)
                .padding(start = 16.dp, top = 8.dp, end = 16.dp, bottom = 14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ActionButton(tr("Отвори", "Open"), Accent, Ink, !busy, Modifier.weight(1f)) {
                    openVideo.launch("video/*")
                }
                ActionButton(tr("Обработи", "Process"), Panel, Color.White, !busy && source != null, Modifier.weight(1f)) {
                    val uri = source ?: return@ActionButton
                    busy = true
                    onBusy(true)
                    frames = 0
                    frameIndex = 0
                    playing = false
                    preview = null
                    status = tr("Чете клипа…", "Reading the clip…")
                    session.start(uri, mode, cutoff, low, high, if (mode == 1) slowGain.roundToInt().toFloat() else gain, look, clipSeconds(mode, slowSeconds, low), { fraction, seconds ->
                        status = tr(
                            "Обработка ${(fraction * 100).roundToInt()}% · ${"%.1f".format(seconds)} сек",
                            "Processing ${(fraction * 100).roundToInt()}% · ${"%.1f".format(seconds)} sec",
                        )
                    }, { count, _, _ ->
                        frames = count
                        clipFps = session.fps
                        playing = false
                        showFrame(0)
                        status = tr("Записва видеото…", "Writing the video…")
                    }, { message ->
                        busy = false
                        onBusy(false)
                        status = message
                    }, { message ->
                        busy = false
                        onBusy(false)
                        status = message
                    })
                }
                ActionButton(tr("Отказ", "Cancel"), Color(0xFFFF4D3A), Color.White, busy, Modifier.weight(1f)) {
                    session.cancel = true
                }
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(0, 1, 2, 3).forEach { id ->
                    val label = modeLabel(id)
                    val selected = mode == id
                    ActionButton(
                        label,
                        if (selected) Accent else Panel,
                        if (selected) Ink else Color.White,
                        !busy,
                        Modifier.weight(1f),
                        padding = 2.dp,
                    ) { mode = id }
                }
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ActionButton(
                    if (look == 2) tr("Черно-бяло ВКЛ", "Black & white ON") else tr("Черно-бяло", "Black & white"),
                    if (look == 2) Accent else Panel,
                    if (look == 2) Ink else Color.White,
                    !busy,
                    Modifier.weight(1f),
                ) { look = if (look == 2) 0 else 2 }
                ActionButton(
                    if (look == 1) tr("Цветове ВКЛ", "Colors ON") else tr("Цветове", "Colors"),
                    if (look == 1) Accent else Panel,
                    if (look == 1) Ink else Color.White,
                    !busy,
                    Modifier.weight(1f),
                ) { look = if (look == 1) 0 else 1 }
            }
            // Always room for two rows, so the video keeps its size in every mode.
            Column(modifier = Modifier.fillMaxWidth().height(SliderRow * 2)) {
                if (mode == 0 || mode == 1) {
                    CompactSlider(tr("Граница", "Cutoff"), cutoff, 0.2f..12f, "${"%.1f".format(cutoff)} Hz") { cutoff = it }
                } else {
                    CompactRange(
                        tr("Честоти", "Range"),
                        low,
                        high,
                        0.1f..16f,
                        "${"%.1f".format(low)}–${"%.1f".format(high)} Hz",
                    ) { from, to ->
                        low = from
                        high = to.coerceAtLeast(from + 0.1f)
                    }
                }
                if (mode != 1) {
                    CompactSlider(tr("Усилване", "Gain"), gain, 0.5f..8f, "${"%.1f".format(gain)}×") { gain = it }
                } else if (look == 0) {
                    // Gray: Gain takes the place of Time, so there are still two rows. The time
                    // set before stays and is shown in the line at the bottom.
                    CompactSlider(tr("Усилване", "Gain"), slowGain, 1f..SLOW_GAIN_MAX, "${"%.0f".format(slowGain)}×") {
                        slowGain = it
                    }
                } else {
                    val shown = clipSeconds(1, slowSeconds, low).roundToInt()
                    CompactSlider(tr("Време", "Time"), slowSeconds, 5f..LONG_SECONDS, tr("$shown сек", "$shown sec")) {
                        slowSeconds = it
                    }
                }
            }
            val shownStatus = status.ifEmpty {
                val limit = clipSeconds(mode, slowSeconds, low).roundToInt()
                when (mode) {
                    2 -> tr(
                        "480 px · $limit сек (5 цикъла на долната граница)",
                        "480 px · $limit sec (5 cycles of the lower limit)",
                    )
                    3 -> tr("480 px · $limit сек · спектърът е без звук", "480 px · $limit sec · spectrum has no sound")
                    else -> tr("480 px · $limit сек", "480 px · $limit sec")
                }
            }
            val shownName = sourceName.ifEmpty { tr("Няма избран клип", "No clip selected") }
            Text(if (source == null) shownStatus else "$shownName    $shownStatus", color = Muted, fontSize = 12.sp)
        }
        if (about) {
            AboutDialog { about = false }
        }
    }
}

/** What the app does, on the black screen before the first result. */
@Composable
private fun IntroText() {
    val lines = listOf(
        tr("Бързи", "Fast") to tr(
            "усилва това, което се мени по-бързо от Границата: трептене, вибрации.",
            "amplifies what changes faster than the Cutoff: flicker, vibration.",
        ),
        tr("Бавни", "Slow") to tr(
            "оставя само бавните промени, бързото се размазва. В сиво показва само това, което бавно се мести, усилено до 20×. Време до 30 сек.",
            "keeps only the slow changes, quick ones blur away. On gray it shows only what slowly moves, up to 20× stronger. Time up to 30 sec.",
        ),
        tr("Лента", "Band") to tr(
            "усилва само честотите между двете граници. Ниската граница иска по-дълъг клип: 0,2 Hz ≈ 25 сек.",
            "amplifies only the speeds between the two limits. A low limit needs a longer clip: 0.2 Hz ≈ 25 sec.",
        ),
        tr("Спектър", "Spectrum") to tr(
            "всеки кадър е една честота. Светлото е силно движение с тази честота.",
            "every frame is one speed. Bright means strong motion at that speed.",
        ),
    )
    Column(
        // No scrolling: the rest of the guide is in the help QR. The bottom 66 dp stay free
        // for the QR and the update arrow.
        modifier = Modifier
            .fillMaxSize()
            .padding(start = 20.dp, top = 12.dp, end = 20.dp, bottom = 66.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterVertically),
    ) {
        Text(
            tr(
                "Всеки пиксел се следи във времето: колко бързо се мени цветът му.",
                "Every pixel is followed through time: how fast its color changes.",
            ),
            color = Color.White,
            fontSize = 13.sp,
            lineHeight = 18.sp,
        )
        lines.forEach { (name, text) ->
            Text(
                androidx.compose.ui.text.buildAnnotatedString {
                    pushStyle(androidx.compose.ui.text.SpanStyle(color = Accent, fontWeight = FontWeight.Bold))
                    append(name)
                    pop()
                    append(" – ")
                    append(text)
                },
                color = Muted,
                fontSize = 13.sp,
                lineHeight = 18.sp,
            )
        }
    }
}

/** A player for the sound only: no picture is attached, the preview draws the frames itself. */
private fun openSound(context: Context, uri: Uri): MediaPlayer? {
    val player = MediaPlayer()
    return try {
        player.setDataSource(context, uri)
        player.prepare()
        player
    } catch (_: Exception) {
        player.release()
        null
    }
}

@Composable
private fun ActionButton(
    text: String,
    background: Color,
    foreground: Color,
    enabled: Boolean,
    modifier: Modifier = Modifier,
    padding: Dp = 8.dp,
    onClick: () -> Unit,
) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.height(30.dp),
        contentPadding = PaddingValues(horizontal = padding, vertical = 0.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = background,
            contentColor = foreground,
            disabledContainerColor = Panel,
            disabledContentColor = Muted,
        ),
        shape = RoundedCornerShape(6.dp),
    ) {
        // A word that does not fit gets a little smaller instead of losing its last letters
        // ("Spectrum" on a narrow phone or with a big system font).
        var fontSize by remember(text) { mutableFloatStateOf(13f) }
        Text(
            text,
            fontSize = fontSize.sp,
            maxLines = 1,
            softWrap = false,
            textAlign = TextAlign.Center,
            onTextLayout = { layout ->
                if (layout.hasVisualOverflow && fontSize > 9f) fontSize -= 0.5f
            },
        )
    }
}

@Composable
private fun CompactSlider(
    title: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    caption: String,
    onChange: (Float) -> Unit,
) {
    SliderLine(title, caption) {
        Slider(
            value = value.coerceIn(range.start, range.endInclusive),
            onValueChange = onChange,
            valueRange = range,
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

/** Two thumbs on one line, for the lower and upper frequency. */
@Composable
private fun CompactRange(
    title: String,
    from: Float,
    to: Float,
    range: ClosedFloatingPointRange<Float>,
    caption: String,
    onChange: (Float, Float) -> Unit,
) {
    val start = from.coerceIn(range.start, range.endInclusive)
    val end = to.coerceIn(start, range.endInclusive)
    SliderLine(title, caption) {
        RangeSlider(
            value = start..end,
            onValueChange = { picked -> onChange(picked.start, picked.endInclusive) },
            valueRange = range,
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

/** Name, slider and value on one line: half the height of a name above a slider. */
@Composable
private fun SliderLine(title: String, caption: String, slider: @Composable () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().height(SliderRow),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, color = Muted, fontSize = 13.sp, maxLines = 1, softWrap = false, modifier = Modifier.width(78.dp))
        Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.Center) { slider() }
        Text(
            caption,
            color = Color.White,
            fontSize = 13.sp,
            maxLines = 1,
            textAlign = TextAlign.End,
            modifier = Modifier.width(84.dp),
        )
    }
}

private val SliderRow = 34.dp

/** Outline up arrow for a newer release, in the style of the other preview icons. */
@Composable
private fun UpdateArrow(modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val w = size.width
        val h = size.height
        val stroke = Stroke(width = w * 0.11f, cap = StrokeCap.Round, join = StrokeJoin.Round)
        val path = Path().apply {
            moveTo(w * 0.2f, h * 0.42f)
            lineTo(w * 0.5f, h * 0.12f)
            lineTo(w * 0.8f, h * 0.42f)
            moveTo(w * 0.5f, h * 0.14f)
            lineTo(w * 0.5f, h * 0.88f)
        }
        drawPath(path, Color.White.copy(alpha = 0.85f), style = stroke)
    }
}

private fun clock(frame: Int, fps: Float): String {
    val total = (frame / fps.coerceAtLeast(1f)).toInt().coerceAtLeast(0)
    return "%d:%02d".format(total / 60, total % 60)
}

private const val ABOUT_EN = "Donate to Dr. Baysinger. He promises to spend it on hookers and beer."
private const val ABOUT_BG = "Дарете на Dr. Baysinger. Той обещава да ги изхарчи за курви и бело."
private const val REVOLUT = "revolut.me/georgi09qc"
private val BTC = listOf(
    "bc1qr84akpfry7sjs6759wwq722fyert9apcarpst6",
    "bc1p6hp5q20u9t9upsjt7425wgqdrs0cr8wnnlf9atu24z92pzsnq85q62uc8e",
)

@Composable
private fun AboutDialog(onClose: () -> Unit) {
    val context = LocalContext.current
    AlertDialog(
        onDismissRequest = onClose,
        containerColor = Panel,
        titleContentColor = Color.White,
        textContentColor = Color.White,
        confirmButton = {
            TextButton(onClick = onClose) { Text("OK", color = Accent) }
        },
        title = { Text("About", fontWeight = FontWeight.Bold) },
        text = {
            Column(
                modifier = Modifier
                    .heightIn(max = 420.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Text(ABOUT_EN)
                Text(ABOUT_BG, modifier = Modifier.padding(top = 12.dp))
                Text("Revolut", fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 20.dp))
                CopyLine(REVOLUT, context)
                Text("BTC address", fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 16.dp))
                BTC.forEach { CopyLine(it, context) }
            }
        },
    )
}

@Composable
private fun CopyLine(value: String, context: Context) {
    Text(
        value,
        color = Accent,
        modifier = Modifier
            .fillMaxWidth()
            .clickable {
                val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                clipboard.setPrimaryClip(ClipData.newPlainText("address", value))
                Toast.makeText(context, "Copied", Toast.LENGTH_SHORT).show()
            }
            .padding(vertical = 6.dp),
    )
}

