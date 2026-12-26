/* Makes dithering dots hard to see (a "direct binary search" halftone).
 *
 * Start from an ordinary dithered picture. Then, for every pixel, try each other
 * ink, and try swapping with a neighbour; keep a change if the picture *as a
 * blurry eye sees it* gets closer to the original. Repeat a few times.
 *
 * The eye is modelled per channel: lightness is seen sharply, colour is not, so
 * the search hides noise in colour and avoids light/dark specks.
 *
 * Since the blur is linear, the effect of a change follows directly from the
 * blurred error at that pixel, so a try costs only a few multiplications. */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define R 7                     /* kernel radius */
#define K (2 * R + 1)
#define MAX_INKS 8
enum { C = 3 };

typedef struct { float v[4]; } vec;     /* lightness, 2 x colour, unused */

static vec opponent(const float *rgb, const float *weight) {
    float y = 0.2126f * rgb[0] + 0.7152f * rgb[1] + 0.0722f * rgb[2];
    vec o = {{ y * weight[0], (rgb[0] - y) * weight[1], (rgb[2] - y) * weight[2], 0 }};
    return o;
}

/* target: RGB bytes, looked up in `curve` (256 floats) to get linear light
 * inks: count * 3 floats, linear light.   out: ink numbers, improved in place
 * Returns the number of passes done, or -1 without memory. */
int refine(const unsigned char *target, const float *curve, const float *inks, int count,
           unsigned char *out, int w, int h, int passes,
           float sigma_light, float sigma_colour, float weight_colour) {
    int W = w + 2 * R, H = h + 2 * R, done = 0;
    vec *err = calloc((size_t)W * H, sizeof(vec));      /* blurred error, with a border */
    vec *raw = calloc((size_t)W * H, sizeof(vec));
    vec *tmp = calloc((size_t)W * H, sizeof(vec));
    unsigned char *active = malloc((size_t)w * h), *next = malloc((size_t)w * h);
    if (!err || !raw || !tmp || !active || !next || count > MAX_INKS) { done = -1; goto end; }

    const float weight[C] = { 1, weight_colour, weight_colour * 0.6f };
    vec ink[MAX_INKS], kernel[K][K];
    float line[C][K];
    for (int i = 0; i < count; i++) ink[i] = opponent(inks + 3 * i, weight);
    for (int c = 0; c < C; c++) {
        /* Blurring twice (once for the eye, once for the search) = wider by sqrt 2. */
        float s = (c ? sigma_colour : sigma_light), sum = 0;
        for (int i = 0; i < K; i++) sum += line[c][i] = expf(-(float)((i - R) * (i - R)) / (4 * s * s));
        for (int i = 0; i < K; i++) line[c][i] /= sum;
    }
    memset(kernel, 0, sizeof kernel);
    for (int y = 0; y < K; y++) for (int x = 0; x < K; x++) for (int c = 0; c < C; c++)
        kernel[y][x].v[c] = line[c][y] * line[c][x];

    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
        const unsigned char *t = target + 3 * (y * w + x);
        float rgb[3] = { curve[t[0]], curve[t[1]], curve[t[2]] };
        vec want = opponent(rgb, weight), *e = &raw[(y + R) * W + x + R];
        for (int c = 0; c < C; c++) e->v[c] = ink[out[y * w + x]].v[c] - want.v[c];
    }
    for (int y = R; y < H - R; y++) for (int x = R; x < W - R; x++)
        for (int i = 0; i < K; i++) for (int c = 0; c < C; c++)
            tmp[y * W + x].v[c] += line[c][i] * raw[y * W + x + i - R].v[c];
    for (int y = R; y < H - R; y++) for (int i = 0; i < K; i++) for (int x = R; x < W - R; x++)
        for (int c = 0; c < C; c++)
            err[y * W + x].v[c] += line[c][i] * tmp[(y + i - R) * W + x].v[c];

    static const int DX[4] = { 1, 0, 1, -1 }, DY[4] = { 0, 1, 1, 1 };
    memset(active, 1, (size_t)w * h);
    for (; done < passes; done++) {
        long changes = 0;
        memset(next, 0, (size_t)w * h);
        for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
            if (!active[y * w + x]) continue;
            int here = out[y * w + x], best_ink = -1, best_swap = -1;
            const vec *e = &err[(y + R) * W + x + R];
            float best = -1e-7f;
            for (int i = 0; i < count; i++) {
                if (i == here) continue;
                float gain = 0;
                for (int c = 0; c < C; c++) {
                    float d = ink[i].v[c] - ink[here].v[c];
                    gain += d * (d * kernel[R][R].v[c] + 2 * e->v[c]);
                }
                if (gain < best) { best = gain; best_ink = i; }
            }
            for (int n = 0; n < 4; n++) {
                int nx = x + DX[n], ny = y + DY[n];
                if (nx < 0 || nx >= w || ny >= h) continue;
                int there = out[ny * w + nx];
                if (there == here) continue;
                const vec *f = &err[(ny + R) * W + nx + R], *k = &kernel[R + DY[n]][R + DX[n]];
                float gain = 0;
                for (int c = 0; c < C; c++) {
                    float d = ink[there].v[c] - ink[here].v[c];
                    gain += 2 * d * (d * (kernel[R][R].v[c] - k->v[c]) + e->v[c] - f->v[c]);
                }
                if (gain < best) { best = gain; best_swap = n; }
            }
            if (best_ink < 0 && best_swap < 0) continue;

            int px[2] = { x, 0 }, py[2] = { y, 0 }, to[2] = { best_ink, here }, edits = 1;
            if (best_swap >= 0) {
                px[1] = x + DX[best_swap]; py[1] = y + DY[best_swap];
                to[0] = out[py[1] * w + px[1]];
                edits = 2;
            }
            for (int i = 0; i < edits; i++) {
                unsigned char *o = &out[py[i] * w + px[i]];
                vec d;
                for (int c = 0; c < 4; c++) d.v[c] = ink[to[i]].v[c] - ink[*o].v[c];
                *o = to[i];
                for (int ky = 0; ky < K; ky++) {
                    float *row = err[(py[i] + ky) * W + px[i]].v;
                    const float *k = kernel[ky][0].v;
                    for (int kx = 0; kx < K; kx++) for (int c = 0; c < 4; c++)
                        row[4 * kx + c] += d.v[c] * k[4 * kx + c];
                }
                /* Only the surroundings of a change are worth another look. */
                for (int ay = py[i] - 2; ay <= py[i] + 2; ay++) for (int ax = px[i] - 2; ax <= px[i] + 2; ax++)
                    if (ax >= 0 && ax < w && ay >= 0 && ay < h) next[ay * w + ax] = 1;
            }
            changes++;
        }
        unsigned char *swap = active; active = next; next = swap;
        if (changes < (long)w * h / 1000) { done++; break; }
    }
end:
    free(err); free(raw); free(tmp); free(active); free(next);
    return done;
}
