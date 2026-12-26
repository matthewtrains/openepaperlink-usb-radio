#include "screen.h"

#include <stdio.h>
#include <string.h>

#include "SubGigRadio.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "hub.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "oepl-radio-v2.h"
#include "sdkconfig.h"
#include "utils.h"

static const char *TAG = "SCREEN";

#ifdef CONFIG_IDF_TARGET_ESP32C6
#define USABLE(n) ((n) <= 23 && (n) != 8 && (n) != 9 && (n) != 12 && (n) != 13 && (n) != 15 && (n) != 16 && (n) != 17)
#else
#define USABLE(n) ((n) != 19 && (n) != 20 && !((n) >= 22 && (n) <= 37) && (n) != 0 && (n) != 3 && \
                   (n) != 45 && (n) != 46 && (n) != 43 && (n) != 44)
#endif
#define PIN_OK(n) (USABLE(n) && (n) != CONFIG_SCK_GPIO && \
                   (n) != CONFIG_MOSI_GPIO && (n) != CONFIG_MISO_GPIO && (n) != CONFIG_CSN_GPIO && \
                   (n) != CONFIG_GDO0_GPIO && (n) != CONFIG_GDO2_GPIO)
_Static_assert(PIN_OK(CONFIG_SCREEN_SDA_GPIO) && PIN_OK(CONFIG_SCREEN_SCL_GPIO) &&
               CONFIG_SCREEN_SDA_GPIO != CONFIG_SCREEN_SCL_GPIO, "a screen pin is in use");

#define STEP_MS 200
#define SEARCH_MS 10000          // looks for a screen this often while there is none
#define HUB_SEARCH_MS 5000       // the hub's touchscreen, every time in this long, and then as often as a small one
#define LOST_MS 15000            // a restart of the server takes less, and is not worth an alarm
#define SHIFT_MS (5 * 60000UL)   // moves the picture by a pixel, against burn-in
#define LOCAL_CONTRAST 0x40
#define DIM_AFTER_MS (3600000UL) // an alarm that nobody saw for this long gets dim

#define WIRING_OK 0x0F

// --- shared with the main loop ---------------------------------------------------------------------
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static uint8_t next[SCREEN_BYTES];     // arriving; only the main loop uses it
static uint8_t picture[SCREEN_BYTES];  // the computer's last complete one
static uint8_t shown[SCREEN_BYTES];    // on the glass, or what would be
static bool havePicture = false, linkUp = false;
static uint8_t showFlags = V2_SCREEN_ON, showContrast = LOCAL_CONTRAST;
static uint32_t linkChangedMs = 0;
static volatile bool present = false;
static volatile uint8_t address = 0;

// --- drawing, only for the pictures without a computer ---------------------------------------------
static const struct {
    char c;
    uint8_t col[5];
} font[] = {
    {'0', {0x3E, 0x51, 0x49, 0x45, 0x3E}},
    {'1', {0x00, 0x42, 0x7F, 0x40, 0x00}},
    {'2', {0x72, 0x49, 0x49, 0x49, 0x46}},
    {'3', {0x21, 0x41, 0x49, 0x4D, 0x33}},
    {'4', {0x18, 0x14, 0x12, 0x7F, 0x10}},
    {'5', {0x27, 0x45, 0x45, 0x45, 0x39}},
    {'6', {0x3C, 0x4A, 0x49, 0x49, 0x31}},
    {'7', {0x41, 0x21, 0x11, 0x09, 0x07}},
    {'8', {0x36, 0x49, 0x49, 0x49, 0x36}},
    {'9', {0x46, 0x49, 0x49, 0x29, 0x1E}},
    {'A', {0x7C, 0x12, 0x11, 0x12, 0x7C}},
    {'B', {0x7F, 0x49, 0x49, 0x49, 0x36}},
    {'C', {0x3E, 0x41, 0x41, 0x41, 0x22}},
    {'D', {0x7F, 0x41, 0x41, 0x41, 0x3E}},
    {'E', {0x7F, 0x49, 0x49, 0x49, 0x41}},
    {'I', {0x00, 0x41, 0x7F, 0x41, 0x00}},
    {'L', {0x7F, 0x40, 0x40, 0x40, 0x40}},
    {'N', {0x7F, 0x04, 0x08, 0x10, 0x7F}},
    {'O', {0x3E, 0x41, 0x41, 0x41, 0x3E}},
    {'P', {0x7F, 0x09, 0x09, 0x09, 0x06}},
    {'R', {0x7F, 0x09, 0x19, 0x29, 0x46}},
    {'S', {0x26, 0x49, 0x49, 0x49, 0x32}},
    {'U', {0x3F, 0x40, 0x40, 0x40, 0x3F}},
    {'V', {0x1F, 0x20, 0x40, 0x20, 0x1F}},
    {'a', {0x20, 0x54, 0x54, 0x78, 0x40}},
    {'b', {0x7F, 0x28, 0x44, 0x44, 0x38}},
    {'c', {0x38, 0x44, 0x44, 0x44, 0x28}},
    {'e', {0x38, 0x54, 0x54, 0x54, 0x18}},
    {'f', {0x00, 0x08, 0x7E, 0x09, 0x02}},
    {'g', {0x18, 0xA4, 0xA4, 0x9C, 0x78}},
    {'h', {0x7F, 0x08, 0x04, 0x04, 0x78}},
    {'i', {0x00, 0x44, 0x7D, 0x40, 0x00}},
    {'k', {0x7F, 0x10, 0x28, 0x44, 0x00}},
    {'l', {0x00, 0x41, 0x7F, 0x40, 0x00}},
    {'m', {0x7C, 0x04, 0x78, 0x04, 0x78}},
    {'n', {0x7C, 0x08, 0x04, 0x04, 0x78}},
    {'o', {0x38, 0x44, 0x44, 0x44, 0x38}},
    {'r', {0x7C, 0x08, 0x04, 0x04, 0x08}},
    {'s', {0x48, 0x54, 0x54, 0x54, 0x24}},
    {'t', {0x04, 0x04, 0x3F, 0x44, 0x24}},
    {'w', {0x3C, 0x40, 0x30, 0x40, 0x3C}},
};

static uint8_t canvas[SCREEN_BYTES];
static uint8_t rotation = 0;  // V2_SCREEN_ROTATION_MASK

static bool vertical(void) { return rotation >= V2_SCREEN_VERTICAL; }

// x and y as someone looking at the case sees them -> the screen's own pixels
static void pixel(int x, int y, bool on) {
    int u = x, v = y;
    if (rotation == V2_SCREEN_HORIZONTAL_FLIPPED) {
        u = 127 - x;
        v = 63 - y;
    } else if (rotation == V2_SCREEN_VERTICAL) {
        u = 127 - y;
        v = x;
    } else if (rotation == V2_SCREEN_VERTICAL_FLIPPED) {
        u = y;
        v = 63 - x;
    }
    if (u < 0 || u > 127 || v < 0 || v > 63) return;
    if (on) canvas[v / 8 * 128 + u] |= 1 << (v % 8);
    else canvas[v / 8 * 128 + u] &= ~(1 << (v % 8));
}

static void text(int x, int y, bool centered, const char *s) {
    if (centered) x -= ((int) strlen(s) * 6 - 1) / 2;
    for (; *s; s++, x += 6) {
        for (size_t g = 0; g < sizeof(font) / sizeof(font[0]); g++) {
            if (font[g].c != *s) continue;
            for (int a = 0; a < 5; a++) {
                for (int b = 0; b < 8; b++) {
                    if (font[g].col[a] >> b & 1) pixel(x + a, y + b, true);
                }
            }
        }
    }
}

static void alarmFrame(int cx, int top, int size) {
    // One pixel narrower than the screen, to leave room for the shift
    const int w = vertical() ? 63 : 127, h = vertical() ? 127 : 63;
    for (int x = 0; x < w; x++) {
        pixel(x, 0, true);
        pixel(x, h - 1, true);
    }
    for (int y = 0; y < h; y++) {
        pixel(0, y, true);
        pixel(w - 1, y, true);
    }
    for (int y = 0; y <= size; y++) {
        const int half = y * (size / 2 + 1) / size;
        const bool mark = (y >= 6 && y <= size - 6) || (y >= size - 3 && y <= size - 2);
        for (int x = -half; x <= half; x++) pixel(cx + x, top + y, !(mark && (x == 0 || x == 1)));
    }
}

static void drawAlarm(const char *a, const char *b, const char *more, const char *c, const char *d) {
    if (vertical()) {
        alarmFrame(31, 8, 24);
        text(31, 42, true, a);
        text(31, 54, true, b);
        text(31, 72, true, more);
        text(31, 96, true, c);
        text(31, 108, true, d);
    } else {
        char line[24];
        alarmFrame(18, 14, 20);
        snprintf(line, sizeof(line), "%s %s", a, b);
        text(38, 10, false, line);
        text(38, 27, false, more);
        snprintf(line, sizeof(line), "%s %s", c, d);
        text(63, 48, true, line);
    }
}

static void drawNoServer(uint32_t lostMs) {
    char since[16];
    const unsigned minutes = lostMs / 60000;
    const char *before = vertical() ? "" : "for ";
    if (minutes < 100) snprintf(since, sizeof(since), "%s%u min", before, minutes ? minutes : 1);
    else snprintf(since, sizeof(since), "%s%u h", before, minutes / 60);
    drawAlarm("NO", "SERVER", since, "Check USB", "cable");
}

static void drawStarting(void) {
    const int cx = vertical() ? 31 : 63, cy = vertical() ? 50 : 20;
    text(cx, cy, true, "OEPL");
    text(cx, cy + 16, true, "Starting");
}

static void drawLocal(bool lost, uint32_t lostMs) {
    memset(canvas, 0, sizeof(canvas));
    if (gSubGigWiring != WIRING_OK) drawAlarm("RADIO", "ERROR", "No answer", "Check the", "wires");
    else if (lost) drawNoServer(lostMs);
    else drawStarting();
}

// --- the screen itself -----------------------------------------------------------------------------
static i2c_master_bus_handle_t bus;
static i2c_master_dev_handle_t dev;

static bool command(const uint8_t *cmds, size_t n) {
    uint8_t buf[32] = {0x00};
    memcpy(buf + 1, cmds, n);
    return i2c_master_transmit(dev, buf, n + 1, 50) == ESP_OK;
}

static bool search(void) {
    static const uint8_t setup[] = {
        0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40, 0x8D, 0x14,  // off; timing; 64 rows; charge pump
        0x20, 0x02, 0xA1, 0xC8, 0xDA, 0x12,                          // page by page; pins at the top
        0x81, LOCAL_CONTRAST, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6,
    };
    for (uint8_t a = 0x3C; a <= 0x3D; a++) {
        if (i2c_master_probe(bus, a, 20) != ESP_OK) continue;
        if (address != a) {
            if (dev) i2c_master_bus_rm_device(dev);
            dev = NULL;
            address = 0;
            const i2c_device_config_t cfg = {.dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = a, .scl_speed_hz = 400000};
            if (i2c_master_bus_add_device(bus, &cfg, &dev) != ESP_OK) return false;
            address = a;
        }
        return command(setup, sizeof(setup));
    }
    return false;
}

static bool sendRow(uint8_t row, const uint8_t *data) {
    static uint8_t buf[129];
    const uint8_t where[] = {(uint8_t) (0xB0 | row), 0x00, 0x10};
    buf[0] = 0x40;
    memcpy(buf + 1, data, 128);
    return command(where, sizeof(where)) && i2c_master_transmit(dev, buf, sizeof(buf), 50) == ESP_OK;
}

// Copies the picture moved by 0 or 1 pixel each way. Pictures leave their last row and column empty.
static void shift(const uint8_t *from, uint8_t *to, int phase) {
    int right = phase == 1 || phase == 2, down = phase >= 2;
    if (rotation == V2_SCREEN_HORIZONTAL_FLIPPED || rotation == V2_SCREEN_VERTICAL) right = -right;
    if (rotation == V2_SCREEN_HORIZONTAL_FLIPPED || rotation == V2_SCREEN_VERTICAL_FLIPPED) down = -down;
    for (int x = 0; x < 128; x++) {
        const int sx = x - right;
        uint64_t col = 0;
        if (sx >= 0 && sx < 128) {
            for (int r = 7; r >= 0; r--) col = col << 8 | from[r * 128 + sx];
        }
        col = down > 0 ? col << 1 : down < 0 ? col >> 1 : col;
        for (int r = 0; r < 8; r++) to[r * 128 + x] = (uint8_t) (col >> (8 * r));
    }
}

static void saveRotation(uint8_t r) {
    nvs_handle_t h;
    if (nvs_open("screen", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_u8(h, "rotation", r);
    nvs_commit(h);
    nvs_close(h);
}

static void screenTask(void *arg) {
    static uint8_t want[SCREEN_BYTES], onGlass[SCREEN_BYTES];
    uint32_t searched = 0;
#ifdef HAVE_HUB
    uint32_t hubSearched = 0;
#endif
    uint8_t saved = rotation;
    int contrast = -1, power = -1;
    bool first = true, whole = true;

    // made here, so that its interrupt runs on this core and not next to the radio's
    const i2c_master_bus_config_t cfg = {
        .i2c_port = -1,
        .sda_io_num = CONFIG_SCREEN_SDA_GPIO,
        .scl_io_num = CONFIG_SCREEN_SCL_GPIO,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    if (i2c_new_master_bus(&cfg, &bus) != ESP_OK) bus = NULL;

    for (;; vTaskDelay(pdMS_TO_TICKS(STEP_MS))) {
        const uint32_t now = getMillis();

        taskENTER_CRITICAL(&lock);
        const uint8_t flags = showFlags;
        const bool link = linkUp, have = havePicture;
        const uint32_t since = now - linkChangedMs;
        uint8_t light = showContrast;
        if (have) memcpy(canvas, picture, sizeof(canvas));
        taskEXIT_CRITICAL(&lock);

        rotation = flags & V2_SCREEN_ROTATION_MASK;
        if (rotation != saved) {
            saved = rotation;
            saveRotation(rotation);
        }
        bool on = flags & V2_SCREEN_ON;
        const bool lost = !link && since > LOST_MS;
#ifdef HAVE_HUB
        if (hubPresent()) {
            const bool alone = (gSubGigWiring != WIRING_OK && !hubWithoutRadio()) || lost || !hubHasPicture();
            if (alone) {
                rotation = V2_SCREEN_HORIZONTAL;
                drawLocal(lost, since);
            }
            hubLocal(alone ? canvas : NULL);
            rotation = saved;
        }
#endif
        if (gSubGigWiring != WIRING_OK || lost || !have) {
            drawLocal(lost, since);
            light = now - linkChangedMs > DIM_AFTER_MS ? 1 : LOCAL_CONTRAST;
            if (have && showContrast < light) light = showContrast;  // not brighter than chosen for the night
        }
        shift(canvas, want, now / SHIFT_MS % 4);

        taskENTER_CRITICAL(&lock);
        memcpy(shown, want, sizeof(shown));
        taskEXIT_CRITICAL(&lock);

        if (!bus) continue;
#ifdef HAVE_HUB
        // It starts later than this program, so it gets a few seconds
        if (!hubPresent() && (now < HUB_SEARCH_MS || now - hubSearched >= SEARCH_MS)) {
            hubSearched = now;
            hubSearch(bus);
        }
        if (hubPresent() && !present) continue;
#endif
        if (!present) {
            if (!first && now - searched < SEARCH_MS) continue;
            first = false;
            searched = now;
            if (!search()) continue;
            contrast = power = -1;
            whole = true;
            present = true;
        }
        bool ok = true;
        for (int r = 0; r < 8 && ok; r++) {
            if (!whole && !memcmp(want + r * 128, onGlass + r * 128, 128)) continue;
            ok = sendRow(r, want + r * 128);
            if (ok) memcpy(onGlass + r * 128, want + r * 128, 128);
        }
        if (ok) whole = false;
        if (ok && contrast != light) {
            // the last two make the lowest step really dark
            const uint8_t c[] = {0x81, light, 0xD9, light < 8 ? 0x11 : 0xF1, 0xDB, light < 8 ? 0x00 : 0x40};
            ok = command(c, sizeof(c));
            contrast = light;
        }
        if (ok && power != on) {
            const uint8_t c[] = {on ? 0xAF : 0xAE};
            ok = command(c, sizeof(c));
            power = on;
        }
        if (!ok) {
            ESP_LOGW(TAG, "the screen stopped answering");
            present = false;
            i2c_master_bus_reset(bus);
        }
    }
}

// --- for the main loop -----------------------------------------------------------------------------
void screenInit(void) {
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();  // only the screen's direction is stored there
        err = nvs_flash_init();
    }
    nvs_handle_t h;
    if (err == ESP_OK && nvs_open("screen", NVS_READONLY, &h) == ESP_OK) {
        uint8_t r = 0;
        if (nvs_get_u8(h, "rotation", &r) == ESP_OK) rotation = r & V2_SCREEN_ROTATION_MASK;
        nvs_close(h);
    }
    showFlags = V2_SCREEN_ON | rotation;
#ifdef HAVE_HUB
    hubInit();
#endif
    linkChangedMs = getMillis();
    // searching for a screen that is not there is no error
    esp_log_level_set("i2c.master", ESP_LOG_NONE);
    xTaskCreatePinnedToCore(screenTask, "screen", 4096, NULL, 1, NULL, portNUM_PROCESSORS - 1);
}

bool screenPresent(void) { return present; }
uint8_t screenAddress(void) { return present ? address : 0; }

void screenLink(bool up) {
    if (up == linkUp) return;
    taskENTER_CRITICAL(&lock);
    linkUp = up;
    linkChangedMs = getMillis();
    taskEXIT_CRITICAL(&lock);
}

bool screenData(uint16_t offset, const uint8_t *data, size_t len) {
    if (offset + len > sizeof(next)) return false;
    memcpy(next + offset, data, len);
    return true;
}

void screenShow(uint8_t flags, uint8_t contrast) {
    taskENTER_CRITICAL(&lock);
    memcpy(picture, next, sizeof(picture));
    havePicture = true;
    showFlags = flags;
    showContrast = contrast;
    taskEXIT_CRITICAL(&lock);
}

void screenRead(uint16_t offset, uint8_t *out, size_t len) {
    taskENTER_CRITICAL(&lock);
    memcpy(out, shown + offset, len);
    taskEXIT_CRITICAL(&lock);
}
