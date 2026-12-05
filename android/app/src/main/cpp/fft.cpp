#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>

#ifndef FFT_STANDALONE
#include <android/log.h>
#include <jni.h>
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, "TemporalFft", __VA_ARGS__)
#else
#include <cstdio>
#define LOGI(...) std::printf(__VA_ARGS__)
#endif

namespace {

constexpr double kPi = 3.14159265358979323846;

int next_pow2(int v) {
    int x = v - 1;
    x |= x >> 1;
    x |= x >> 2;
    x |= x >> 4;
    x |= x >> 8;
    x |= x >> 16;
    return x + 1;
}

void fft_radix2(double* re, double* im, int n, bool inverse) {
    int j = 0;
    for (int i = 1; i < n; i++) {
        int bit = n >> 1;
        while (j & bit) {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
        if (i < j) {
            std::swap(re[i], re[j]);
            std::swap(im[i], im[j]);
        }
    }
    for (int length = 2; length <= n; length <<= 1) {
        double ang = 2.0 * kPi / length * (inverse ? 1.0 : -1.0);
        double wlen_re = std::cos(ang);
        double wlen_im = std::sin(ang);
        for (int i = 0; i < n; i += length) {
            double w_re = 1.0;
            double w_im = 0.0;
            int half = length >> 1;
            for (int k = 0; k < half; k++) {
                double u_re = re[i + k];
                double u_im = im[i + k];
                double v_re = re[i + k + half] * w_re - im[i + k + half] * w_im;
                double v_im = re[i + k + half] * w_im + im[i + k + half] * w_re;
                re[i + k] = u_re + v_re;
                im[i + k] = u_im + v_im;
                re[i + k + half] = u_re - v_re;
                im[i + k + half] = u_im - v_im;
                double next_re = w_re * wlen_re - w_im * wlen_im;
                w_im = w_re * wlen_im + w_im * wlen_re;
                w_re = next_re;
            }
        }
    }
    if (inverse) {
        double inv = 1.0 / n;
        for (int i = 0; i < n; i++) {
            re[i] *= inv;
            im[i] *= inv;
        }
    }
}

struct Plan {
    int n = 0;
    int bins = 0;
    int m = 0;
    bool pow2 = false;
    double* cos_c = nullptr;
    double* sin_c = nullptr;
    double* k_re = nullptr;
    double* k_im = nullptr;

    bool init(int length) {
        free();
        n = length;
        bins = length / 2 + 1;
        pow2 = length > 0 && (length & (length - 1)) == 0;
        m = (pow2 || length <= 1) ? length : next_pow2(2 * length - 1);
        cos_c = (double*)std::calloc(length, sizeof(double));
        sin_c = (double*)std::calloc(length, sizeof(double));
        k_re = (double*)std::calloc(m, sizeof(double));
        k_im = (double*)std::calloc(m, sizeof(double));
        if (!cos_c || !sin_c || !k_re || !k_im) return false;
        if (!pow2 && length > 1) {
            for (int i = 0; i < length; i++) {
                double theta = kPi * (double)i * (double)i / (double)length;
                double c = std::cos(theta);
                double s = std::sin(theta);
                cos_c[i] = c;
                sin_c[i] = s;
                k_re[i] = c;
                k_im[i] = s;
                if (i != 0) {
                    k_re[m - i] = c;
                    k_im[m - i] = s;
                }
            }
            fft_radix2(k_re, k_im, m, false);
        }
        return true;
    }

    void free() {
        std::free(cos_c);
        std::free(sin_c);
        std::free(k_re);
        std::free(k_im);
        cos_c = sin_c = k_re = k_im = nullptr;
    }

    ~Plan() { free(); }
};

struct Scratch {
    double* a_re = nullptr;
    double* a_im = nullptr;
    double* full_re = nullptr;
    double* full_im = nullptr;
    double* re_b = nullptr;
    double* im_b = nullptr;
    double* time = nullptr;
    float* ch[3] = {nullptr, nullptr, nullptr};
    float* series = nullptr;
    float* flat = nullptr;
    int* hist = nullptr;

    bool alloc(const Plan& plan, bool with_hist) {
        a_re = (double*)std::calloc(plan.m, sizeof(double));
        a_im = (double*)std::calloc(plan.m, sizeof(double));
        full_re = (double*)std::calloc(plan.n, sizeof(double));
        full_im = (double*)std::calloc(plan.n, sizeof(double));
        re_b = (double*)std::calloc(plan.bins, sizeof(double));
        im_b = (double*)std::calloc(plan.bins, sizeof(double));
        time = (double*)std::calloc(plan.n, sizeof(double));
        series = (float*)std::calloc(plan.n, sizeof(float));
        flat = (float*)std::calloc(plan.n, sizeof(float));
        for (int c = 0; c < 3; c++) ch[c] = (float*)std::calloc(plan.n, sizeof(float));
        if (with_hist) hist = (int*)std::calloc(4096, sizeof(int));
        return a_re && a_im && full_re && full_im && re_b && im_b && time && series && flat && ch[0] && ch[1] && ch[2] &&
               (!with_hist || hist);
    }

    void free() {
        std::free(a_re);
        std::free(a_im);
        std::free(full_re);
        std::free(full_im);
        std::free(re_b);
        std::free(im_b);
        std::free(time);
        std::free(series);
        std::free(flat);
        for (float*& p : ch) {
            std::free(p);
            p = nullptr;
        }
        std::free(hist);
        a_re = a_im = full_re = full_im = re_b = im_b = time = nullptr;
        series = nullptr;
        flat = nullptr;
        hist = nullptr;
    }

    ~Scratch() { free(); }
};

void dft_complex(const Plan& plan, Scratch& s, double* re, double* im) {
    int n = plan.n;
    if (plan.pow2) {
        fft_radix2(re, im, n, false);
        return;
    }
    std::memset(s.a_re, 0, (size_t)plan.m * sizeof(double));
    std::memset(s.a_im, 0, (size_t)plan.m * sizeof(double));
    for (int i = 0; i < n; i++) {
        double c = plan.cos_c[i];
        double sn = plan.sin_c[i];
        double xr = re[i];
        double xi = im[i];
        s.a_re[i] = xr * c + xi * sn;
        s.a_im[i] = xi * c - xr * sn;
    }
    fft_radix2(s.a_re, s.a_im, plan.m, false);
    for (int i = 0; i < plan.m; i++) {
        double r = s.a_re[i] * plan.k_re[i] - s.a_im[i] * plan.k_im[i];
        double iv = s.a_re[i] * plan.k_im[i] + s.a_im[i] * plan.k_re[i];
        s.a_re[i] = r;
        s.a_im[i] = iv;
    }
    fft_radix2(s.a_re, s.a_im, plan.m, true);
    for (int k = 0; k < n; k++) {
        double c = plan.cos_c[k];
        double sn = plan.sin_c[k];
        re[k] = s.a_re[k] * c + s.a_im[k] * sn;
        im[k] = s.a_im[k] * c - s.a_re[k] * sn;
    }
}

void rfft(const Plan& plan, Scratch& s, const float* x, double* out_re, double* out_im) {
    int n = plan.n;
    if (plan.pow2) {
        for (int i = 0; i < n; i++) {
            s.a_re[i] = x[i];
            s.a_im[i] = 0.0;
        }
        fft_radix2(s.a_re, s.a_im, n, false);
        for (int k = 0; k < plan.bins; k++) {
            out_re[k] = s.a_re[k];
            out_im[k] = s.a_im[k];
        }
        return;
    }
    for (int i = 0; i < n; i++) {
        s.full_re[i] = x[i];
        s.full_im[i] = 0.0;
    }
    dft_complex(plan, s, s.full_re, s.full_im);
    for (int k = 0; k < plan.bins; k++) {
        out_re[k] = s.full_re[k];
        out_im[k] = s.full_im[k];
    }
}

void irfft(const Plan& plan, Scratch& s, const double* re_b, const double* im_b, double* time) {
    int n = plan.n;
    int bins = plan.bins;
    for (int k = 0; k < bins; k++) {
        s.full_re[k] = re_b[k];
        s.full_im[k] = -im_b[k];
    }
    for (int k = 1; k < bins; k++) {
        int mirror = n - k;
        if (mirror >= bins && mirror < n) {
            s.full_re[mirror] = re_b[k];
            s.full_im[mirror] = im_b[k];
        }
    }
    dft_complex(plan, s, s.full_re, s.full_im);
    double inv = 1.0 / n;
    for (int t = 0; t < n; t++) time[t] = s.full_re[t] * inv;
}

// Size of the jump where the clip wraps around, for one pixel and color.
// The FFT treats the clip as a loop: when a pixel ends brighter than it starts, the jump
// from the last frame back to the first is smeared over both ends, and the first and last
// frames show a ghost of each other. filter_series takes away a line with this rise first.
// It costs one pass, unlike mirroring the clip (twice the time).
// The jump is measured where the loop closes: a short straight fit (about 1/6 s, at least
// 3 frames) at each end, carried half a frame past the edge. A plain mean of the ends was
// tried and failed: over half a period of a vibration it invents a tilt that is not there.
// Same rule as _edge_line in temporal.py.
double edge_rise(const float* x, int n, double fps) {
    int edge = (int)std::lround(fps / 6.0);
    if (edge > n / 4) edge = n / 4;
    if (edge < 3) edge = 3;
    if (edge > n) edge = n;
    double mid = (edge - 1) / 2.0;
    double sxx = 0.0, head_sum = 0.0, head_tx = 0.0, tail_sum = 0.0, tail_tx = 0.0;
    for (int i = 0; i < edge; i++) {
        double t = i - mid;
        sxx += t * t;
        head_sum += x[i];
        head_tx += t * x[i];
        tail_sum += x[n - edge + i];
        tail_tx += t * x[n - edge + i];
    }
    if (sxx <= 0.0) return 0.0;
    double reach = (edge + 1) / 2.0;
    double start = head_sum / edge - reach * head_tx / sxx;
    double end = tail_sum / edge + reach * tail_tx / sxx;
    return end - start;
}

// Weight of frame t in the edge line. Zero mean, so the average color stays as it was.
inline double edge_weight(int t, int n) {
    return (t + 0.5) / n - 0.5;
}

void filter_series(
    const Plan& plan,
    Scratch& s,
    const float* x,
    int mode,
    double fps,
    double cutoff,
    double low,
    double high,
    double gain,
    float* dest,
    int look
) {
    const double rise = edge_rise(x, plan.n, fps);
    for (int t = 0; t < plan.n; t++) s.flat[t] = (float)(x[t] - rise * edge_weight(t, plan.n));
    rfft(plan, s, s.flat, s.re_b, s.im_b);
    if (mode == 3) {
        for (int k = 0; k < plan.bins; k++) {
            double mag = std::log1p(std::hypot(s.re_b[k], s.im_b[k]));
            dest[k] = (float)mag;
        }
        return;
    }
    for (int k = 0; k < plan.bins; k++) {
        double freq = k * fps / plan.n;
        bool keep = false;
        if (mode == 0) keep = freq >= cutoff;
        else if (mode == 1) keep = freq <= cutoff;
        else keep = freq >= low && freq <= high;
        if (!keep) {
            s.re_b[k] = 0.0;
            s.im_b[k] = 0.0;
        }
    }
    // Slow on gray: only how the picture moves away from its average, so the still background
    // turns gray and weak slow changes (sway, sagging, breathing) can be amplified up to 20x.
    const bool slow_gray = mode == 1 && look == 0;
    if (slow_gray) {
        s.re_b[0] = 0.0;
        s.im_b[0] = 0.0;
    }
    if ((plan.n % 2) == 0) s.im_b[plan.n / 2] = 0.0;
    irfft(plan, s, s.re_b, s.im_b, s.time);
    for (int t = 0; t < plan.n; t++) {
        double v = s.time[t];
        // The line is the slowest change of all, so Slow gets it back. Fast and Band drop it;
        // with a visible picture they add the original frame, line included.
        if (mode == 1) {
            v += rise * edge_weight(t, plan.n);
            if (slow_gray) v = 128.0 + gain * v;
        } else v = (look == 0 ? 128.0 : x[t]) + gain * v;
        if (v < 0.0) v = 0.0;
        if (v > 255.0) v = 255.0;
        dest[t] = (float)v;
    }
}

void direct_dft(const double* re, const double* im, int n, double* out_re, double* out_im) {
    for (int k = 0; k < n; k++) {
        double sr = 0.0;
        double si = 0.0;
        for (int t = 0; t < n; t++) {
            double ang = -2.0 * kPi * k * t / n;
            double c = std::cos(ang);
            double s = std::sin(ang);
            sr += re[t] * c - im[t] * s;
            si += re[t] * s + im[t] * c;
        }
        out_re[k] = sr;
        out_im[k] = si;
    }
}

int check_length(int n) {
    std::vector<double> re(n), im(n, 0.0), exp_re(n), exp_im(n);
    uint32_t state = (uint32_t)n * 9973u + 17u;
    for (int i = 0; i < n; i++) {
        state = state * 1664525u + 1013904223u;
        re[i] = (int)(state % 1000) / 50.0 - 10.0;
    }
    direct_dft(re.data(), im.data(), n, exp_re.data(), exp_im.data());
    Plan plan;
    if (!plan.init(n)) return n;
    Scratch scratch;
    if (!scratch.alloc(plan, false)) return n;
    std::vector<float> x(n);
    for (int i = 0; i < n; i++) x[i] = (float)re[i];
    std::vector<double> got_re(n), got_im(n);
    for (int i = 0; i < n; i++) {
        scratch.full_re[i] = re[i];
        scratch.full_im[i] = 0.0;
    }
    dft_complex(plan, scratch, scratch.full_re, scratch.full_im);
    double err = 0.0;
    for (int k = 0; k < n; k++) {
        err = std::max(err, std::abs(scratch.full_re[k] - exp_re[k]));
        err = std::max(err, std::abs(scratch.full_im[k] - exp_im[k]));
    }
    if (err > 1e-6) return n;
    rfft(plan, scratch, x.data(), scratch.re_b, scratch.im_b);
    irfft(plan, scratch, scratch.re_b, scratch.im_b, scratch.time);
    for (int t = 0; t < n; t++) {
        if (std::abs(scratch.time[t] - re[t]) > 1e-4) return n;
    }
    return 0;
}

int check_highpass() {
    const int n = 32;
    Plan plan;
    if (!plan.init(n)) return 1000;
    Scratch scratch;
    if (!scratch.alloc(plan, false)) return 1000;
    std::vector<float> x(n);
    for (int t = 0; t < n; t++) {
        x[t] = (float)(40.0 + 3.0 * std::sin(2.0 * kPi * 2.0 * t / n));
    }
    filter_series(plan, scratch, x.data(), 0, (double)n, 1.5, 0.0, 0.0, 2.0, scratch.ch[0], 1);
    filter_series(plan, scratch, x.data(), 0, (double)n, 1.5, 0.0, 0.0, 2.0, scratch.ch[1], 0);
    for (int t = 0; t < n; t++) {
        double wave = std::sin(2.0 * kPi * 2.0 * t / n);
        // Not exact any more: the edge line reads the end of a clean sine as a small jump.
        if (std::abs(scratch.ch[0][t] - (40.0 + 9.0 * wave)) > 1.5) return 1000;
        if (std::abs(scratch.ch[1][t] - (128.0 + 6.0 * wave)) > 1.5) return 1001;
    }
    return 0;
}

// A pixel that brightens steadily for 10 seconds: the ends must not bleed into each other.
// Without the edge line Slow was 70 levels off at the first and last frames.
int check_edges() {
    const int n = 300;
    Plan plan;
    if (!plan.init(n)) return 1100;
    Scratch scratch;
    if (!scratch.alloc(plan, false)) return 1100;
    std::vector<float> x(n);
    for (int t = 0; t < n; t++) x[t] = (float)(40.0 + 160.0 * t / (n - 1));
    filter_series(plan, scratch, x.data(), 1, 30.0, 2.0, 0.0, 0.0, 1.0, scratch.ch[0], 1);
    filter_series(plan, scratch, x.data(), 0, 30.0, 2.0, 0.0, 0.0, 3.0, scratch.ch[1], 0);
    // Slow on gray, gain 4: the ramp minus its average, times 4, around 128.
    filter_series(plan, scratch, x.data(), 1, 30.0, 2.0, 0.0, 0.0, 4.0, scratch.ch[2], 0);
    for (int t = 0; t < n; t++) {
        double gray = 128.0 + 4.0 * (x[t] - 120.0);
        if (gray < 0.0) gray = 0.0;
        if (gray > 255.0) gray = 255.0;
        if (std::abs(scratch.ch[2][t] - gray) > 2.0) return 1103;
        if (std::abs(scratch.ch[0][t] - x[t]) > 1.0) return 1101;
        if (std::abs(scratch.ch[1][t] - 128.0) > 1.0) return 1102;
    }
    return 0;
}

}  // namespace

int temporal_self_test() {
    const int lengths[] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 16, 30, 300};
    for (int n : lengths) {
        int code = check_length(n);
        if (code != 0) return code;
    }
    int code = check_highpass();
    if (code != 0) return code;
    return check_edges();
}

namespace {

using Progress = std::function<bool(int, int)>;

// One band of rows: every frame of the clip, but only h rows of the picture.
struct Clip {
    int w = 0;
    int h = 0;
    int count = 0;
    uint8_t* samples = nullptr;
    uint32_t* out = nullptr;
    float* mags = nullptr;
};

size_t frame_bytes(const Clip& clip) {
    return (size_t)clip.w * (size_t)clip.h * 3u;
}

void load_series(const Clip& clip, int channel, int y, int x, int n, float* dest) {
    size_t stride = frame_bytes(clip);
    size_t pixel = ((size_t)y * (size_t)clip.w + (size_t)x) * 3u + (size_t)channel;
    for (int t = 0; t < n; t++) dest[t] = (float)clip.samples[(size_t)t * stride + pixel];
}

struct Job {
    Clip* clip = nullptr;
    const Plan* plan = nullptr;
    int mode = 0;
    double fps = 30;
    double cutoff = 2;
    double low = 0.5;
    double high = 3;
    double gain = 3;
    int look = 0;
    // Slow on gray: mean of each frame and color over the whole picture (n * 3), else null.
    const float* frame_mean = nullptr;
    float floor = 0;
    float ref = 1;
    std::vector<int> bins;
    std::atomic<int> next{0};
    std::atomic<int> done{0};
    std::atomic<int> finished{0};
    std::atomic<bool> cancel{false};
    std::atomic<bool> failed{false};
    std::mutex hist_mu;
    int total_hist[4096] = {};
};

int worker_count(int height) {
    unsigned hc = std::thread::hardware_concurrency();
    int workers = hc == 0 ? 4 : (int)hc;
    if (workers < 2) workers = 2;
    if (workers > 8) workers = 8;
    if (workers > height) workers = height;
    return workers;
}

void color_row(Job& job, int y, Scratch& scratch) {
    Clip& clip = *job.clip;
    const Plan& plan = *job.plan;
    for (int x = 0; x < clip.w; x++) {
        for (int c = 0; c < 3; c++) {
            load_series(clip, c, y, x, plan.n, scratch.series);
            if (job.frame_mean) {
                for (int t = 0; t < plan.n; t++) scratch.series[t] -= job.frame_mean[(size_t)t * 3 + c];
            }
            filter_series(plan, scratch, scratch.series, job.mode, job.fps, job.cutoff, job.low, job.high, job.gain, scratch.ch[c], job.look);
        }
        for (int t = 0; t < plan.n; t++) {
            int r = (int)scratch.ch[0][t];
            int g = (int)scratch.ch[1][t];
            int b = (int)scratch.ch[2][t];
            if (job.look == 2) {
                int yv = (int)(0.299 * r + 0.587 * g + 0.114 * b + 0.5);
                if (yv < 0) yv = 0;
                if (yv > 255) yv = 255;
                r = g = b = yv;
            }
            clip.out[(size_t)t * clip.w * clip.h + y * clip.w + x] =
                0xFF000000u | ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)b;
        }
    }
}

// Spectrum magnitudes of one row. Keeps them in clip.mags when it is set and
// counts them in the histogram when the scratch has one.
void mag_row(Job& job, int y, Scratch& scratch) {
    Clip& clip = *job.clip;
    const Plan& plan = *job.plan;
    for (int x = 0; x < clip.w; x++) {
        for (int c = 0; c < 3; c++) {
            load_series(clip, c, y, x, plan.n, scratch.series);
            filter_series(plan, scratch, scratch.series, 3, job.fps, job.cutoff, job.low, job.high, job.gain, scratch.ch[0], 0);
            const float* mags = scratch.ch[0];
            if (clip.mags) {
                float* dest = clip.mags + (((size_t)c * clip.h + y) * clip.w + x) * plan.bins;
                std::memcpy(dest, mags, (size_t)plan.bins * sizeof(float));
            }
            if (scratch.hist) {
                for (int k : job.bins) {
                    if (k <= 0) continue;
                    int bin = (int)((mags[k] / 24.f) * 4095.f);
                    if (bin < 0) bin = 0;
                    if (bin > 4095) bin = 4095;
                    scratch.hist[bin]++;
                }
            }
        }
    }
}

void paint_row(Job& job, int y, Scratch& scratch) {
    Clip& clip = *job.clip;
    const Plan& plan = *job.plan;
    float floor = job.floor;
    float span = job.ref - floor;
    if (span < 1e-6f) span = 1e-6f;
    float bright = job.gain > 0.0 ? (float)job.gain : 1.f;
    int frames = (int)job.bins.size();
    for (int x = 0; x < clip.w; x++) {
        for (int frame = 0; frame < frames; frame++) {
            int k = job.bins[frame];
            int r = 0, g = 0, b = 0;
            for (int c = 0; c < 3; c++) {
                float mag = clip.mags[(((size_t)c * clip.h + y) * clip.w + x) * plan.bins + k];
                float scaled = (mag - floor) / span * bright;
                if (scaled < 0.f) scaled = 0.f;
                if (scaled > 1.f) scaled = 1.f;
                int value = (int)(scaled * 255.f);
                if (c == 0) r = value;
                else if (c == 1) g = value;
                else b = value;
            }
            if (job.look == 2) {
                int yv = (int)(0.299 * r + 0.587 * g + 0.114 * b + 0.5);
                if (yv < 0) yv = 0;
                if (yv > 255) yv = 255;
                r = g = b = yv;
            }
            clip.out[(size_t)frame * clip.w * clip.h + y * clip.w + x] =
                0xFF000000u | ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)b;
        }
    }
    (void)scratch;
}

void spectrum_row(Job& job, int y, Scratch& scratch) {
    mag_row(job, y, scratch);
    paint_row(job, y, scratch);
}

// Runs body over every row of the current band. Progress is reported as
// base + finished rows out of total, always from the calling thread.
int run_parallel(const Progress& progress, Job& job, bool with_hist, void (*body)(Job&, int, Scratch&), int base, int total) {
    int height = job.clip->h;
    int workers = worker_count(height);
    job.next.store(0);
    job.done.store(0);
    job.finished.store(0);
    std::vector<std::thread> threads;
    threads.reserve(workers);
    for (int w = 0; w < workers; w++) {
        threads.emplace_back([&, with_hist] {
            Scratch scratch;
            if (!scratch.alloc(*job.plan, with_hist)) {
                job.failed.store(true);
                job.cancel.store(true);
                job.finished.fetch_add(1);
                return;
            }
            while (!job.cancel.load()) {
                int y = job.next.fetch_add(1);
                if (y >= height) break;
                body(job, y, scratch);
                job.done.fetch_add(1);
            }
            if (with_hist && scratch.hist) {
                std::lock_guard<std::mutex> lock(job.hist_mu);
                for (int i = 0; i < 4096; i++) job.total_hist[i] += scratch.hist[i];
            }
            job.finished.fetch_add(1);
        });
    }
    auto report = [&](int done) { return progress ? progress(base + done, total) : false; };
    while (job.finished.load() < workers) {
        if (report(job.done.load())) job.cancel.store(true);
        if (job.done.load() >= height && !job.cancel.load()) break;
        std::this_thread::sleep_for(std::chrono::milliseconds(15));
    }
    for (auto& thread : threads) {
        if (thread.joinable()) thread.join();
    }
    if (report(job.done.load())) job.cancel.store(true);
    if (job.failed.load()) return -2;
    if (job.cancel.load()) return -5;
    return 0;
}

// Magnitude at quantile q of the histogram (bins span 0..24).
float hist_quantile(const int* hist, double q) {
    long long total = 0;
    for (int i = 0; i < 4096; i++) total += hist[i];
    if (total <= 0) return 0.f;
    long long target = (long long)(q * (double)total);
    if (target < 1) target = 1;
    long long acc = 0;
    int bin = 4095;
    for (int i = 0; i < 4096; i++) {
        acc += hist[i];
        if (acc >= target) {
            bin = i;
            break;
        }
    }
    return (float)((bin + 0.5) / 4095.0 * 24.0);
}

// Black at the median magnitude, white at the 99.5th percentile. Log magnitudes sit close
// together, so scaling from zero turned almost every pixel white. Same rule as temporal.py.
void spectrum_levels(const int* hist, float* floor, float* ref) {
    float top = hist_quantile(hist, 0.995);
    if (top < 1e-6f) top = 1.f;
    float mid = hist_quantile(hist, 0.5);
    if (top - mid <= 1e-6f) mid = 0.f;
    *floor = mid;
    *ref = top;
}

bool seek_to(std::FILE* file, int64_t offset) {
#if defined(_WIN32)
    return _fseeki64(file, offset, SEEK_SET) == 0;
#else
    return fseeko64(file, (off64_t)offset, SEEK_SET) == 0;
#endif
}

struct BandBuffers {
    uint8_t* samples = nullptr;
    uint32_t* out = nullptr;
    float* mags = nullptr;

    void release() {
        std::free(samples);
        std::free(out);
        std::free(mags);
        samples = nullptr;
        out = nullptr;
        mags = nullptr;
    }

    ~BandBuffers() { release(); }
};

struct OpenFiles {
    std::FILE* src = nullptr;
    std::FILE* dst = nullptr;

    ~OpenFiles() {
        if (src) std::fclose(src);
        if (dst) std::fclose(dst);
    }
};

// Filters the whole clip as one timeline.
// src: frames * height * width * 3 bytes (R, G, B), frame after frame.
// dst: output frames * height * width ARGB words (little endian), frame after frame.
// The picture is cut into bands of rows so that memory stays near budget bytes,
// but every pixel always sees all frames. forced_rows > 0 fixes the band height.
// Returns the number of output frames, or -1 bad input, -2 no memory,
// -3 too few frames, -5 stopped, -6 file error.
int filter_files(
    const char* src_path,
    const char* dst_path,
    int w,
    int h,
    int n,
    float fps,
    int mode,
    float cutoff,
    float low,
    float high,
    float gain,
    int look,
    long long budget,
    int forced_rows,
    const Progress& progress
) {
    if (w < 2 || h < 2 || w > 4096 || h > 4096) return -1;
    if (mode < 0 || mode > 3) return -1;
    if (n < 4) return -3;
    if (n > 20000) return -1;
    Plan plan;
    if (!plan.init(n)) return -2;
    Job job;
    job.plan = &plan;
    job.mode = mode;
    job.fps = fps < 1.f ? 30.0 : (double)fps;
    job.cutoff = cutoff;
    job.low = low;
    job.high = high;
    job.gain = gain;
    job.look = look;
    if (mode == 3) {
        if (job.high > job.low) {
            for (int k = 0; k < plan.bins; k++) {
                double freq = k * job.fps / plan.n;
                if (freq >= job.low && freq <= job.high) job.bins.push_back(k);
            }
            if (job.bins.empty()) {
                int best = 0;
                double mid = (job.low + job.high) * 0.5;
                double best_d = 1e300;
                for (int k = 0; k < plan.bins; k++) {
                    double distance = std::abs(k * job.fps / plan.n - mid);
                    if (distance < best_d) {
                        best_d = distance;
                        best = k;
                    }
                }
                job.bins.push_back(best);
            }
        } else {
            job.bins.resize(plan.bins);
            for (int k = 0; k < plan.bins; k++) job.bins[k] = k;
        }
    }
    const int out_frames = mode == 3 ? (int)job.bins.size() : n;
    const size_t row_src = (size_t)w * 3u;
    const size_t row_dst = (size_t)w * 4u;
    const size_t row_mags = mode == 3 ? (size_t)3 * w * plan.bins * sizeof(float) : 0;
    const size_t per_row = (size_t)n * row_src + (size_t)out_frames * row_dst + row_mags;
    long long want = budget > 0 ? budget : (48LL << 20);
    long long fit = want / (long long)per_row;
    int rows = forced_rows > 0 ? forced_rows : (int)std::min<long long>(std::max<long long>(fit, 1), h);
    if (rows > h) rows = h;

    BandBuffers buf;
    while (true) {
        buf.samples = (uint8_t*)std::malloc((size_t)n * rows * row_src);
        buf.out = (uint32_t*)std::malloc((size_t)out_frames * rows * row_dst);
        if (mode == 3) buf.mags = (float*)std::malloc((size_t)rows * row_mags);
        if (buf.samples && buf.out && (mode != 3 || buf.mags)) break;
        buf.release();
        if (rows <= 1) return -2;
        rows /= 2;
    }
    LOGI("filter %dx%d frames=%d out=%d rows=%d\n", w, h, n, out_frames, rows);

    OpenFiles files;
    files.src = std::fopen(src_path, "rb");
    if (!files.src) return -6;
    files.dst = std::fopen(dst_path, "w+b");
    if (!files.dst) return -6;

    const int64_t src_frame = (int64_t)h * (int64_t)row_src;
    const int64_t dst_frame = (int64_t)h * (int64_t)row_dst;
    Clip clip;
    clip.w = w;
    clip.count = n;
    clip.samples = buf.samples;
    clip.out = buf.out;
    job.clip = &clip;

    auto read_band = [&](int y0, int r) {
        size_t block = (size_t)r * row_src;
        for (int t = 0; t < n; t++) {
            if (!seek_to(files.src, (int64_t)t * src_frame + (int64_t)y0 * (int64_t)row_src)) return false;
            if (std::fread(buf.samples + (size_t)t * block, 1, block, files.src) != block) return false;
        }
        return true;
    };
    auto write_band = [&](int y0, int r) {
        size_t pixels = (size_t)r * w;
        for (int t = 0; t < out_frames; t++) {
            if (!seek_to(files.dst, (int64_t)t * dst_frame + (int64_t)y0 * (int64_t)row_dst)) return false;
            if (std::fwrite(buf.out + (size_t)t * pixels, sizeof(uint32_t), pixels, files.dst) != pixels) return false;
        }
        return true;
    };

    const int total = mode == 3 ? 2 * h : h;
    int code = 0;
    if (mode == 3) {
        // First pass: one brightness reference for the whole clip.
        clip.mags = nullptr;
        for (int y0 = 0; y0 < h; y0 += rows) {
            int r = std::min(rows, h - y0);
            clip.h = r;
            if (!read_band(y0, r)) return -6;
            code = run_parallel(progress, job, true, mag_row, y0, total);
            if (code != 0) return code;
        }
        spectrum_levels(job.total_hist, &job.floor, &job.ref);
        clip.mags = buf.mags;
        for (int y0 = 0; y0 < h; y0 += rows) {
            int r = std::min(rows, h - y0);
            clip.h = r;
            if (!read_band(y0, r)) return -6;
            code = run_parallel(progress, job, false, spectrum_row, h + y0, total);
            if (code != 0) return code;
            if (!write_band(y0, r)) return -6;
        }
    } else {
        // Slow on gray amplifies up to 20x, and then the camera's own brightness and white
        // balance changes tint the whole picture. They change every pixel alike, so the mean
        // of each frame (per color) is taken away first; what moves in one part stays.
        // One extra straight read of the file. Same as frame_mean in temporal.py.
        std::vector<float> means;
        if (mode == 1 && look == 0) {
            means.assign((size_t)n * 3, 0.f);
            std::vector<uint8_t> frame((size_t)src_frame);
            if (!seek_to(files.src, 0)) return -6;
            const double pixels = (double)w * h;
            for (int t = 0; t < n; t++) {
                if (std::fread(frame.data(), 1, frame.size(), files.src) != frame.size()) return -6;
                double sum[3] = {0.0, 0.0, 0.0};
                for (size_t i = 0; i < frame.size(); i += 3) {
                    sum[0] += frame[i];
                    sum[1] += frame[i + 1];
                    sum[2] += frame[i + 2];
                }
                for (int c = 0; c < 3; c++) means[(size_t)t * 3 + c] = (float)(sum[c] / pixels);
            }
            job.frame_mean = means.data();
        }
        for (int y0 = 0; y0 < h; y0 += rows) {
            int r = std::min(rows, h - y0);
            clip.h = r;
            if (!read_band(y0, r)) return -6;
            code = run_parallel(progress, job, false, color_row, y0, total);
            if (code != 0) return code;
            if (!write_band(y0, r)) return -6;
        }
    }
    std::FILE* dst = files.dst;
    files.dst = nullptr;
    if (std::fclose(dst) != 0) return -6;
    return out_frames;
}

}  // namespace

#ifndef FFT_STANDALONE

namespace {

bool call_progress(JNIEnv* env, jobject progress, jmethodID method, int done, int total) {
    if (progress == nullptr || method == nullptr) return false;
    jboolean stop = env->CallBooleanMethod(progress, method, done, total);
    if (env->ExceptionCheck()) {
        env->ExceptionClear();
        return true;
    }
    return stop == JNI_TRUE;
}

}  // namespace

extern "C" JNIEXPORT jint JNICALL
Java_com_temporalfpt_app_NativeFilter_selfTest(JNIEnv*, jclass) {
    return temporal_self_test();
}

extern "C" JNIEXPORT jint JNICALL
Java_com_temporalfpt_app_NativeFilter_filterFiles(
    JNIEnv* env,
    jclass,
    jstring src,
    jstring dst,
    jint width,
    jint height,
    jint frames,
    jfloat fps,
    jint mode,
    jfloat cutoff,
    jfloat low,
    jfloat high,
    jfloat gain,
    jint look,
    jlong budget,
    jobject progress
) {
    if (src == nullptr || dst == nullptr) return -1;
    jmethodID method = nullptr;
    if (progress != nullptr) {
        method = env->GetMethodID(env->GetObjectClass(progress), "onRow", "(II)Z");
        if (env->ExceptionCheck()) {
            env->ExceptionClear();
            method = nullptr;
        }
    }
    const char* src_path = env->GetStringUTFChars(src, nullptr);
    const char* dst_path = env->GetStringUTFChars(dst, nullptr);
    int code = -1;
    if (src_path != nullptr && dst_path != nullptr) {
        Progress report = [&](int done, int total) { return call_progress(env, progress, method, done, total); };
        code = filter_files(src_path, dst_path, width, height, frames, fps, mode, cutoff, low, high, gain, look, budget, 0, report);
    }
    if (src_path != nullptr) env->ReleaseStringUTFChars(src, src_path);
    if (dst_path != nullptr) env->ReleaseStringUTFChars(dst, dst_path);
    return code;
}

#else

namespace {

bool read_all(const char* path, std::vector<uint8_t>& data) {
    std::FILE* file = std::fopen(path, "rb");
    if (!file) return false;
    data.clear();
    uint8_t chunk[4096];
    size_t got = 0;
    while ((got = std::fread(chunk, 1, sizeof(chunk), file)) > 0) data.insert(data.end(), chunk, chunk + got);
    std::fclose(file);
    return true;
}

// Cutting the picture into bands must give exactly the same frames as one band.
int band_test() {
    const int w = 7, h = 11, n = 37;
    const char* src = "fft_band_src.bin";
    const char* one = "fft_band_one.bin";
    const char* cut = "fft_band_cut.bin";
    std::FILE* file = std::fopen(src, "wb");
    if (!file) return 2000;
    uint32_t seed = 12345u;
    for (int t = 0; t < n; t++) {
        for (int i = 0; i < w * h * 3; i++) {
            seed = seed * 1664525u + 1013904223u;
            double wave = std::sin(2.0 * kPi * 3.0 * t / 30.0 + i * 0.1);
            int v = (int)(120.0 + 40.0 * wave + (double)((seed >> 24) % 30));
            std::fputc(v & 255, file);
        }
    }
    std::fclose(file);
    for (int mode = 0; mode <= 3; mode++) {
        int a = filter_files(src, one, w, h, n, 30.f, mode, 2.f, 0.5f, 6.f, 3.f, 1, 0, h, nullptr);
        if (a <= 0) return 2010 + mode;
        std::vector<uint8_t> whole;
        if (!read_all(one, whole) || whole.size() != (size_t)a * w * h * 4) return 2020 + mode;
        for (int rows : {1, 2, 4}) {
            int b = filter_files(src, cut, w, h, n, 30.f, mode, 2.f, 0.5f, 6.f, 3.f, 1, 0, rows, nullptr);
            if (b != a) return 2030 + mode;
            std::vector<uint8_t> parts;
            if (!read_all(cut, parts) || parts != whole) return 2040 + mode;
        }
    }
    // Slow on gray uses the mean of whole frames: bands must still give the same frames.
    {
        int a = filter_files(src, one, w, h, n, 30.f, 1, 2.f, 0.5f, 6.f, 5.f, 0, 0, h, nullptr);
        if (a <= 0) return 2060;
        std::vector<uint8_t> whole;
        if (!read_all(one, whole)) return 2061;
        for (int rows : {1, 3}) {
            if (filter_files(src, cut, w, h, n, 30.f, 1, 2.f, 0.5f, 6.f, 5.f, 0, 0, rows, nullptr) != a) return 2062;
            std::vector<uint8_t> parts;
            if (!read_all(cut, parts) || parts != whole) return 2063;
        }
    }
    // Slow on gray: the whole picture slowly brightening and turning red (what the camera
    // does by itself) must stay gray; a patch that slowly changes on its own must show.
    {
        const char* drift_src = "fft_drift_src.bin";
        std::FILE* drift = std::fopen(drift_src, "wb");
        if (!drift) return 2070;
        for (int t = 0; t < n; t++) {
            double slow = std::sin(2.0 * kPi * 0.4 * t / 30.0);
            for (int y = 0; y < h; y++) {
                for (int x = 0; x < w; x++) {
                    bool patch = x < 2 && y < 2;
                    double base = 100.0 + 10.0 * slow + (patch ? 10.0 * slow : 0.0);
                    std::fputc((int)std::lround(base + 6.0 * slow), drift);
                    std::fputc((int)std::lround(base), drift);
                    std::fputc((int)std::lround(base), drift);
                }
            }
        }
        std::fclose(drift);
        int a = filter_files(drift_src, one, w, h, n, 30.f, 1, 2.f, 0.5f, 6.f, 3.f, 0, 0, 0, nullptr);
        std::remove(drift_src);
        if (a != n) return 2071;
        std::vector<uint8_t> out;
        if (!read_all(one, out)) return 2072;
        double far = 0.0, near = 0.0;
        for (int t = 0; t < n; t++) {
            for (int y = 0; y < h; y++) {
                for (int x = 0; x < w; x++) {
                    const uint8_t* px = out.data() + (((size_t)t * h + y) * w + x) * 4;
                    double dev = 0.0;
                    for (int c = 0; c < 3; c++) dev = std::max(dev, std::abs((double)px[c] - 128.0));
                    if (x < 2 && y < 2) near = std::max(near, dev);
                    else if (x > 3) far = std::max(far, dev);
                }
            }
        }
        if (far > 8.0) return 2073;
        if (near < 15.0) return 2074;
    }
    // Default gain 3 must leave a picture: black below the median, not a white screen.
    int spec = filter_files(src, one, w, h, n, 30.f, 3, 2.f, 0.5f, 6.f, 3.f, 0, 0, 0, nullptr);
    if (spec <= 0) return 2050;
    std::vector<uint8_t> painted;
    if (!read_all(one, painted)) return 2051;
    size_t white = 0, black = 0, values = 0;
    for (size_t i = 0; i + 3 < painted.size(); i += 4) {
        for (int c = 0; c < 3; c++) {
            uint8_t v = painted[i + c];
            if (v >= 250) white++;
            if (v <= 5) black++;
            values++;
        }
    }
    if (values == 0 || white * 2 >= values) return 2052;
    if (black * 10 <= values * 3) return 2053;
    std::remove(src);
    std::remove(one);
    std::remove(cut);
    return 0;
}

}  // namespace

int main() {
    int code = temporal_self_test();
    if (code == 0) code = band_test();
    if (code != 0) {
        std::fprintf(stderr, "fail %d\n", code);
        return 1;
    }
    std::printf("ok\n");
    return 0;
}

#endif
