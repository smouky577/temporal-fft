package com.temporalfpt.app

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.os.Build
import android.provider.MediaStore
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel

const val HELP_BG = """TEMPORAL FFT – как работи
Всеки пиксел и всеки цвят се следи във времето: колко бързо се мени. 1 Hz = веднъж в секунда. Най-бързото, което се вижда, е половината от fps (15 Hz при 30 fps).

БУТОНИ
• Отвори – избира клип.
• Обработи – чете клипа (смалява го до 480 px), филтрира го и го записва в Movies/Temporal FFT.
• Отказ – спира обработката.
• Пусни / Спри – пуска резултата със звука на оригинала. Плъзгачът над него мести кадъра.

РЕЖИМИ
• Бързи – усилва това, което се мени по-бързо от Граница: трептене, вибрации. 10 сек.
• Бавни – оставя само промените, по-бавни от Граница. Бързото и шумът се размазват. Клип с над 55 fps се чете с 30 fps.
• Лента – усилва само честотите между двете граници на Честоти. Дължина = 5 цикъла на долната граница, 10–30 сек (0,2 Hz = 25 сек).
• Спектър – всеки кадър е една честота от Честоти. Светлото е силно движение с тази честота. 10 сек, записва се с 10 кадъра/с, без звук.

ИЗГЛЕД
• Двата изключени – движението се рисува върху сиво.
• Цветове – картината остава, усиленото се добавя върху нея.
• Черно-бяло – същото, но в черно-бяло.
Включва се само единият.

ПЛЪЗГАЧИ
• Граница (Бързи, Бавни) – 0,2–12 Hz.
• Честоти (Лента, Спектър) – долна и горна граница, 0,1–16 Hz.
• Усилване – колко силно е движението, 0,5–8×. При Спектър – колко светъл е.
• Бавни в сиво: Усилване 1–20×, неподвижното става сиво. Махат се общите промени на целия кадър (яркост на камерата). За големи усилвания ползвай стойка.
• Бавни с Цветове или Черно-бяло: Време 5–30 сек.

Ако мястото в телефона не стига, клипът се съкращава. Долу пише колко секунди са влезли."""

const val HELP_EN = """TEMPORAL FFT – how it works
Every pixel and every color is followed through time: how fast it changes. 1 Hz = once a second. The fastest you can see is half the fps (15 Hz at 30 fps).

BUTTONS
• Open – picks a clip.
• Process – reads the clip (scaled down to 480 px), filters it and saves it to Movies/Temporal FFT.
• Cancel – stops the processing.
• Play / Stop – plays the result with the sound of the original. The slider above it moves the frame.

MODES
• Fast – amplifies what changes faster than the Cutoff: flicker, vibration. 10 sec.
• Slow – keeps only the changes slower than the Cutoff. Quick motion and noise blur away. A clip over 55 fps is read at 30 fps.
• Band – amplifies only the speeds between the two ends of Range. Length = 5 cycles of the lower end, 10–30 sec (0.2 Hz = 25 sec).
• Spectrum – every frame is one speed from Range. Bright means strong motion at that speed. 10 sec, saved at 10 frames/s, no sound.

LOOK
• Both off – the motion is drawn on gray.
• Colors – the picture stays, the amplified part is added to it.
• Black & white – the same, in black and white.
Only one can be on.

SLIDERS
• Cutoff (Fast, Slow) – 0.2–12 Hz.
• Range (Band, Spectrum) – lower and upper end, 0.1–16 Hz.
• Gain – how strong the motion is, 0.5–8×. In Spectrum – how bright it is.
• Slow on gray: Gain 1–20×, still areas turn gray. Changes of the whole frame (camera brightness) are taken away. For high gain use a stand.
• Slow with Colors or Black & white: Time 5–30 sec.

If the phone runs out of room, the clip is shortened. The line at the bottom says how many seconds went in."""

/** QR code with the help text: black on white, [quiet] modules of margin, [cell] px per module. */
fun helpQrBitmap(text: String, cell: Int, quiet: Int = 4): Bitmap {
    val hints = mapOf(
        EncodeHintType.CHARACTER_SET to "UTF-8",
        EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.L,
        EncodeHintType.MARGIN to 0,
    )
    val matrix = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, 0, 0, hints)
    val modules = matrix.width
    val side = (modules + quiet * 2) * cell
    val pixels = IntArray(side * side) { Color.WHITE }
    for (y in 0 until modules) {
        for (x in 0 until modules) {
            if (!matrix.get(x, y)) continue
            val top = (y + quiet) * cell
            val left = (x + quiet) * cell
            for (dy in 0 until cell) {
                val row = (top + dy) * side + left
                for (dx in 0 until cell) pixels[row + dx] = Color.BLACK
            }
        }
    }
    return Bitmap.createBitmap(pixels, side, side, Bitmap.Config.ARGB_8888)
}

/** Saves the QR as a PNG in Pictures/Temporal FFT. Returns true on success. */
fun saveHelpQr(context: Context, english: Boolean): Boolean {
    val bitmap = helpQrBitmap(if (english) HELP_EN else HELP_BG, 8)
    val values = ContentValues().apply {
        put(MediaStore.Images.Media.DISPLAY_NAME, "temporal-fft-help-${if (english) "en" else "bg"}.png")
        put(MediaStore.Images.Media.MIME_TYPE, "image/png")
        if (Build.VERSION.SDK_INT >= 29) {
            put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/Temporal FFT")
            put(MediaStore.Images.Media.IS_PENDING, 1)
        }
    }
    val resolver = context.contentResolver
    val uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return false
    return try {
        resolver.openOutputStream(uri)?.use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
            ?: error("no stream")
        if (Build.VERSION.SDK_INT >= 29) {
            resolver.update(uri, ContentValues().apply { put(MediaStore.Images.Media.IS_PENDING, 0) }, null, null)
        }
        true
    } catch (_: Exception) {
        resolver.delete(uri, null, null)
        false
    }
}
