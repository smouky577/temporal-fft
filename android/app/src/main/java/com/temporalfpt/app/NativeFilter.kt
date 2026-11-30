package com.temporalfpt.app

fun interface RowProgress {
    fun onRow(done: Int, total: Int): Boolean
}

object NativeFilter {
    init {
        System.loadLibrary("temporalfpt")
    }

    @JvmStatic external fun selfTest(): Int

    /**
     * Filters the whole clip as one timeline, a band of rows at a time.
     * source: frames of width * height * 3 bytes (R, G, B).
     * output: written in the [FrameStore] layout.
     * Returns the number of output frames, or -1 bad input, -2 no memory,
     * -3 too few frames, -5 stopped, -6 file error.
     */
    @JvmStatic external fun filterFiles(
        source: String,
        output: String,
        width: Int,
        height: Int,
        frames: Int,
        fps: Float,
        mode: Int,
        cutoff: Float,
        low: Float,
        high: Float,
        gain: Float,
        look: Int,
        budget: Long,
        progress: RowProgress,
    ): Int
}
