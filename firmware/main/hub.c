#include "hub.h"

#include <stdlib.h>
#include <string.h>

#include "SubGigRadio.h"
#include "blockcache.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_rom_crc.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "miniz.h"
#include "nvs.h"
#include "oepl-radio-v2.h"
#include "radio.h"
#include "sdkconfig.h"
#include "utils.h"

#ifdef CONFIG_OEPL_SC01_PLUS
#include "esp_lcd_panel_io.h"
#include "freertos/semphr.h"
#else
#include "driver/rmt_tx.h"
#include "driver/spi_master.h"
#endif

static const char *TAG = "HUB";

#ifdef CONFIG_OEPL_SC01_PLUS
// The WT32-SC01 Plus: all of this is fixed on the board. The panel and its touch controller share the reset pin.
#define TOUCH_RST_GPIO 4
#define BACKLIGHT_GPIO 45
#define BIT_OF(n) (1ULL << (n))
// Only these six are on its I/O plug
#define PLUG (BIT_OF(10) | BIT_OF(11) | BIT_OF(12) | BIT_OF(13) | BIT_OF(14) | BIT_OF(21))
_Static_assert((BIT_OF(CONFIG_SCK_GPIO) | BIT_OF(CONFIG_MOSI_GPIO) | BIT_OF(CONFIG_MISO_GPIO) | BIT_OF(CONFIG_CSN_GPIO) |
                BIT_OF(CONFIG_GDO0_GPIO) | BIT_OF(CONFIG_GDO2_GPIO)) == PLUG, "the CC1101 is not on the I/O plug");
_Static_assert(CONFIG_SCREEN_SDA_GPIO == 6 && CONFIG_SCREEN_SCL_GPIO == 5, "not the touch controller's pins");
#else
#define TOUCH_RST_GPIO CONFIG_HUB_TOUCH_RST_GPIO
#define BACKLIGHT_GPIO CONFIG_HUB_BACKLIGHT_GPIO
// Not 0, 45 and 46 (start-up), 19 and 20 (USB), 26 to 37 (memory), 43 and 44 (UART)
#define HUB_PIN_OK(n) ((n) != 0 && (n) != 45 && (n) != 46 && (n) != 19 && (n) != 20 && !((n) >= 22 && (n) <= 37) &&       \
                       (n) != 43 && (n) != 44 && (n) != CONFIG_SCK_GPIO && (n) != CONFIG_MOSI_GPIO &&                     \
                       (n) != CONFIG_MISO_GPIO && (n) != CONFIG_CSN_GPIO && (n) != CONFIG_GDO0_GPIO &&                    \
                       (n) != CONFIG_GDO2_GPIO && (n) != CONFIG_SCREEN_SDA_GPIO && (n) != CONFIG_SCREEN_SCL_GPIO)
#define BIT_OF(n) (1ULL << (n))
#define HUB_PINS (BIT_OF(CONFIG_HUB_TOUCH_RST_GPIO) | BIT_OF(CONFIG_HUB_CS_GPIO) | BIT_OF(CONFIG_HUB_RS_GPIO) |            \
                  BIT_OF(CONFIG_HUB_MOSI_GPIO) | BIT_OF(CONFIG_HUB_RST_GPIO) | BIT_OF(CONFIG_HUB_SCK_GPIO) |               \
                  BIT_OF(CONFIG_HUB_BACKLIGHT_GPIO) | BIT_OF(CONFIG_HUB_LIGHTS_GPIO) | BIT_OF(CONFIG_HUB_BUZZER_GPIO) |     \
                  BIT_OF(CONFIG_HUB_BUZZER2_GPIO) | BIT_OF(CONFIG_HUB_LUX_VCC_GPIO) | BIT_OF(CONFIG_HUB_LUX_SCL_GPIO) |     \
                  BIT_OF(CONFIG_HUB_LUX_SDA_GPIO) | BIT_OF(CONFIG_HUB_TEMP_VCC_GPIO) | BIT_OF(CONFIG_HUB_TEMP_SCL_GPIO) |   \
                  BIT_OF(CONFIG_HUB_TEMP_SDA_GPIO) | BIT_OF(CONFIG_HUB_TEMP_GND_GPIO))
_Static_assert(__builtin_popcountll(HUB_PINS) == 17, "two parts of the hub share a pin");
_Static_assert(HUB_PIN_OK(CONFIG_HUB_TOUCH_RST_GPIO) && HUB_PIN_OK(CONFIG_HUB_CS_GPIO) && HUB_PIN_OK(CONFIG_HUB_RS_GPIO) &&
               HUB_PIN_OK(CONFIG_HUB_MOSI_GPIO) && HUB_PIN_OK(CONFIG_HUB_RST_GPIO) && HUB_PIN_OK(CONFIG_HUB_SCK_GPIO) &&
               HUB_PIN_OK(CONFIG_HUB_BACKLIGHT_GPIO) && HUB_PIN_OK(CONFIG_HUB_LIGHTS_GPIO) && HUB_PIN_OK(CONFIG_HUB_BUZZER_GPIO) &&
               HUB_PIN_OK(CONFIG_HUB_BUZZER2_GPIO) && HUB_PIN_OK(CONFIG_HUB_LUX_VCC_GPIO) && HUB_PIN_OK(CONFIG_HUB_LUX_SCL_GPIO) &&
               HUB_PIN_OK(CONFIG_HUB_LUX_SDA_GPIO) && HUB_PIN_OK(CONFIG_HUB_TEMP_VCC_GPIO) && HUB_PIN_OK(CONFIG_HUB_TEMP_SCL_GPIO) &&
               HUB_PIN_OK(CONFIG_HUB_TEMP_SDA_GPIO) && HUB_PIN_OK(CONFIG_HUB_TEMP_GND_GPIO), "a pin of the hub is in use");
#endif

#define TICK_MS 10
#define TOUCH_MS 20
#define TOUCH_LOST 100  // failed readings in a row: 2 s
#define SENSOR_MS 5000
#define DIM_AFTER_MS 3600000UL
#define LIGHTS 8
#define TOUCH_ADDRESS 0x38
#define LUX_ADDRESS 0x23   // BH1750
#define TEMP_ADDRESS 0x44  // SHT40
#define PIXELS (V2_HUB_BAND_BYTES / 2)
#define OPEN_TRIES 40
#define OPEN_HEAP (76 * 1024)  // free before it takes its own 47 KB

// --- between the main loop and the task ------------------------------------------------------------
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static i2c_master_dev_handle_t touchDev;
static volatile bool answering = false;  // the touch controller answers
static volatile bool wanted = false;   // open it, in the main loop, which owns the memory
static bool opened = false;
static int openTries = 0;
static TaskHandle_t task;
static QueueHandle_t touches;

static uint8_t *in[2];         // packed areas: one arrives while the other is drawn
static int filling = 0;
static uint8_t *out;           // an unpacked area
static tinfl_decompressor *unpacker;
static struct v2HubDraw area;  // what the task draws while busy is set
static volatile bool busy = false;
static volatile bool drawn = false;
static struct v2HubInfo info = {.lux = V2_HUB_NO_LUX, .temperature = V2_HUB_NO_TEMPERATURE};

static struct v2HubSet look = {.backlight = 0};
static struct v2HubNote notes[V2_HUB_NOTES];
static uint8_t noteCount = 0;
static bool newNotes = false;

static uint8_t oled[1024];  // what screen.c wants shown while there is no computer
static bool local = false;
static uint8_t localSerial = 0;
static uint32_t localSince = 0;

// --- the panel -------------------------------------------------------------------------------------
static volatile bool panelTried = false;  // the emulator, which has no such bus, sets it to go on without the panel
static bool flipped = false;

#ifdef CONFIG_OEPL_SC01_PLUS
#define COMMAND_MAX 16
static esp_lcd_panel_io_handle_t panel;
static SemaphoreHandle_t panelSent;

static bool pixelsSent(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *event, void *arg) {
    BaseType_t woken = pdFALSE;
    xSemaphoreGiveFromISR(panelSent, &woken);
    return woken == pdTRUE;
}

static void panelCommand(uint8_t command, const void *data, size_t n) {
    if (!panel) return;
    if (n <= COMMAND_MAX) {
        esp_lcd_panel_io_tx_param(panel, command, data, n);
    } else if (esp_lcd_panel_io_tx_color(panel, command, data, n) == ESP_OK) {
        xSemaphoreTake(panelSent, pdMS_TO_TICKS(500));  // the memory is used again after this
    }
}

static bool panelBus(void) {
    const esp_lcd_i80_bus_config_t bus = {
        .dc_gpio_num = 0,
        .wr_gpio_num = 47,
        .clk_src = LCD_CLK_SRC_DEFAULT,
        .data_gpio_nums = {9, 46, 3, 8, 18, 17, 16, 15},
        .bus_width = 8,
        .max_transfer_bytes = V2_HUB_BAND_BYTES,
    };
    const esp_lcd_panel_io_i80_config_t io = {
        .cs_gpio_num = -1,  // it is the only one on this bus
        .pclk_hz = 20000000,
        .trans_queue_depth = 1,
        .on_color_trans_done = pixelsSent,
        .lcd_cmd_bits = 8,
        .lcd_param_bits = 8,
        .dc_levels = {.dc_data_level = 1},
    };
    static esp_lcd_i80_bus_handle_t handle;
    panelSent = xSemaphoreCreateBinary();
    return panelSent && esp_lcd_new_i80_bus(&bus, &handle) == ESP_OK && esp_lcd_new_panel_io_i80(handle, &io, &panel) == ESP_OK;
}

// The start-up commands that programs known to run on this board use (LovyanGFX, TFT_eSPI)
static const uint8_t setup[] = {
    // command, number of bytes, bytes
    0xF0, 1, 0xC3, 0xF0, 1, 0x96, 0x3A, 1, 0x55,
    0xB4, 1, 0x01, 0xB6, 3, 0x80, 0x02, 0x3B,
    0xE8, 8, 0x40, 0x8A, 0x00, 0x00, 0x29, 0x19, 0xA5, 0x33,
    0xC1, 1, 0x06, 0xC2, 1, 0xA7, 0xC5, 1, 0x18,
    0xE0, 14, 0xF0, 0x09, 0x0B, 0x06, 0x04, 0x15, 0x2F, 0x54, 0x42, 0x3C, 0x17, 0x14, 0x18, 0x1B,
    0xE1, 14, 0xE0, 0x09, 0x0B, 0x06, 0x04, 0x03, 0x2B, 0x43, 0x42, 0x3B, 0x16, 0x14, 0x17, 0x1B,
    0xF0, 1, 0x3C, 0xF0, 1, 0x69,
};

// Its pin would reset the touch controller too, so this is done with a command
static void panelReset(void) { panelCommand(0x01, NULL, 0); }
#else
static spi_device_handle_t panel;

static void panelSend(bool data, const void *bytes, size_t n) {
    if (!panel) return;
    gpio_set_level(CONFIG_HUB_RS_GPIO, data);
    spi_transaction_t t = {.length = 8 * n, .tx_buffer = bytes};
    if (n <= 4) {
        t.flags = SPI_TRANS_USE_TXDATA;
        memcpy(t.tx_data, bytes, n);
    }
    spi_device_transmit(panel, &t);
}

static void panelCommand(uint8_t command, const void *data, size_t n) {
    panelSend(false, &command, 1);
    if (n) panelSend(true, data, n);
}

static bool panelBus(void) {
    const uint64_t pins = BIT_OF(CONFIG_HUB_RS_GPIO) | BIT_OF(CONFIG_HUB_RST_GPIO);
    const gpio_config_t io = {.pin_bit_mask = pins, .mode = GPIO_MODE_OUTPUT};
    gpio_config(&io);
    const spi_bus_config_t bus = {
        .mosi_io_num = CONFIG_HUB_MOSI_GPIO,
        .miso_io_num = -1,
        .sclk_io_num = CONFIG_HUB_SCK_GPIO,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = V2_HUB_BAND_BYTES,
    };
    const spi_device_interface_config_t dev = {
        .clock_speed_hz = CONFIG_HUB_SPI_MHZ * 1000000,
        .spics_io_num = CONFIG_HUB_CS_GPIO,
        .queue_size = 1,
    };
    return spi_bus_initialize(SPI3_HOST, &bus, SPI_DMA_CH_AUTO) == ESP_OK && spi_bus_add_device(SPI3_HOST, &dev, &panel) == ESP_OK;
}

// The start-up commands of the module's maker (lcdwiki.com, MSP3526)
static const uint8_t setup[] = {
    // command, number of bytes, bytes
    0x3A, 1, 0x55,
    0xF0, 1, 0xC3, 0xF0, 1, 0x96,
    0xB4, 1, 0x02, 0xB7, 1, 0xC6, 0xC0, 2, 0xC0, 0x00, 0xC1, 1, 0x13, 0xC2, 1, 0xA7, 0xC5, 1, 0x21,
    0xE8, 8, 0x40, 0x8A, 0x1B, 0x1B, 0x23, 0x0A, 0xAC, 0x33,
    0xE0, 14, 0xD2, 0x05, 0x08, 0x06, 0x05, 0x02, 0x2A, 0x44, 0x46, 0x39, 0x15, 0x15, 0x2D, 0x32,
    0xE1, 14, 0x96, 0x08, 0x0C, 0x09, 0x09, 0x25, 0x2E, 0x43, 0x42, 0x35, 0x11, 0x11, 0x28, 0x2E,
    0xF0, 1, 0x3C, 0xF0, 1, 0x69,
};

static void panelReset(void) {
    gpio_set_level(CONFIG_HUB_RST_GPIO, 0);
    vTaskDelay(pdMS_TO_TICKS(100));
    gpio_set_level(CONFIG_HUB_RST_GPIO, 1);
}
#endif

static void panelDirection(void) {
    // Landscape: the pins are on the right, or on the left if flipped
    const uint8_t way = flipped ? 0xE8 : 0x28;
    panelCommand(0x36, &way, 1);
}

static void panelStart(void) {
    panelReset();
    vTaskDelay(pdMS_TO_TICKS(120));
    panelCommand(0x11, NULL, 0);
    vTaskDelay(pdMS_TO_TICKS(120));
    panelDirection();
    for (size_t i = 0; i < sizeof(setup); i += 2 + setup[i + 1]) {
        uint8_t bytes[16];
        memcpy(bytes, setup + i + 2, setup[i + 1]);  // DMA cannot read from flash
        panelCommand(setup[i], bytes, setup[i + 1]);
    }
    vTaskDelay(pdMS_TO_TICKS(120));
    panelCommand(0x21, NULL, 0);
}

static void panelArea(int x, int y, int w, int h, const void *pixels) {
    const int x2 = x + w - 1, y2 = y + h - 1;
    const uint8_t cols[] = {x >> 8, x, x2 >> 8, x2}, rows[] = {y >> 8, y, y2 >> 8, y2};
    panelCommand(0x2A, cols, 4);
    panelCommand(0x2B, rows, 4);
    panelCommand(0x2C, pixels, (size_t) w * h * 2);
}

// The small screen's picture, three times as large in the middle
static void panelLocal(const uint8_t *small) {
    enum { BAND = 16, LEFT = (V2_HUB_WIDTH - 3 * 128) / 2, TOP = (V2_HUB_HEIGHT - 3 * 64) / 2 };
    uint16_t *p = (uint16_t *) out;
    for (int y = 0; y < V2_HUB_HEIGHT; y += BAND) {
        for (int i = 0; i < BAND * V2_HUB_WIDTH; i++) {
            const int u = i % V2_HUB_WIDTH - LEFT, v = y + i / V2_HUB_WIDTH - TOP;
            const bool on = u >= 0 && v >= 0 && u < 3 * 128 && v < 3 * 64 && small[v / 3 / 8 * 128 + u / 3] >> v / 3 % 8 & 1;
            p[i] = on ? __builtin_bswap16(0xFD8B) : __builtin_bswap16(0x10C2);
        }
        panelArea(0, y, V2_HUB_WIDTH, BAND, out);
    }
}

// --- touch -----------------------------------------------------------------------------------------
static int touchMissed = 0;
static bool down = false;
static struct v2HubTouch last;

static void touchTell(uint8_t kind) {
    last.kind = kind;
    xQueueSend(touches, &last, 0);
    if (radioWakeTask) xTaskNotifyGive(radioWakeTask);
}

static void touchRead(void) {
    static const uint8_t reg = 0x02;
    uint8_t b[5];
    if (i2c_master_transmit_receive(touchDev, &reg, 1, b, sizeof(b), 20) != ESP_OK) {
        if (++touchMissed == TOUCH_LOST) {
            ESP_LOGW(TAG, "the touchscreen stopped answering");
            answering = false;
            down = false;
        }
        return;
    }
    touchMissed = 0;
    const int fingers = b[0] & 0x0F;
    const bool now = fingers == 1 || fingers == 2;  // it reports nonsense while it starts
    if (now) {
        // as the panel is upright, with its pins at the bottom
        int tx = (b[1] & 0x0F) << 8 | b[2], ty = (b[3] & 0x0F) << 8 | b[4];
        if (tx >= V2_HUB_HEIGHT) tx = V2_HUB_HEIGHT - 1;
        if (ty >= V2_HUB_WIDTH) ty = V2_HUB_WIDTH - 1;
        last.x = flipped ? V2_HUB_WIDTH - 1 - ty : ty;
        last.y = flipped ? tx : V2_HUB_HEIGHT - 1 - tx;
    }
    if (now != down) {
        down = now;
        touchTell(down ? V2_HUB_DOWN : V2_HUB_UP);
    }
}

// --- backlight -------------------------------------------------------------------------------------
#define FULL 1023

static void backlightStart(void) {
    const ledc_timer_config_t light = {.speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_10_BIT, .timer_num = LEDC_TIMER_0, .freq_hz = 5000};
    const ledc_channel_config_t c = {.speed_mode = LEDC_LOW_SPEED_MODE, .channel = LEDC_CHANNEL_0, .timer_sel = LEDC_TIMER_0, .gpio_num = BACKLIGHT_GPIO};
    ledc_timer_config(&light);
    ledc_channel_config(&c);
}

static void pwm(ledc_channel_t channel, uint32_t duty) {
    ledc_set_duty(LEDC_LOW_SPEED_MODE, channel, duty);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, channel);
}

static void backlight(int target) {
    static int now = 0, set = -1;
    if (now < target) now += target - now > 8 ? 8 : target - now;
    if (now > target) now -= now - target > 8 ? 8 : now - target;
    if (now == set) return;
    set = now;
    // Eyes see the lower steps as larger ones
    const uint32_t duty = now * now * FULL / (255 * 255);
    pwm(LEDC_CHANNEL_0, now && !duty ? 1 : duty);
}

#ifndef CONFIG_OEPL_SC01_PLUS  // which has no pins left for any of these
// --- light bar and buzzer --------------------------------------------------------------------------
static rmt_channel_handle_t lightChannel;
static rmt_encoder_handle_t lightEncoder;

static void lightsStart(void) {
    const rmt_tx_channel_config_t cfg = {
        .gpio_num = CONFIG_HUB_LIGHTS_GPIO,
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .resolution_hz = 10000000,
        .mem_block_symbols = 48,
        .trans_queue_depth = 1,
    };
    const rmt_bytes_encoder_config_t bits = {
        .bit0 = {.level0 = 1, .duration0 = 3, .level1 = 0, .duration1 = 9},
        .bit1 = {.level0 = 1, .duration0 = 9, .level1 = 0, .duration1 = 3},
        .flags.msb_first = 1,
    };
    if (rmt_new_tx_channel(&cfg, &lightChannel) != ESP_OK) return;
    if (rmt_new_bytes_encoder(&bits, &lightEncoder) != ESP_OK || rmt_enable(lightChannel) != ESP_OK) lightEncoder = NULL;
}

static void lightsShow(const struct v2HubSet *s, uint32_t now) {
    static uint8_t wire[3 * LIGHTS];
    static uint32_t sent = UINT32_MAX;
    int part = 256;
    if (s->flags & V2_HUB_PULSE) {
        const int t = now % 2000;
        part = 40 + 216 * (t < 1000 ? t : 2000 - t) / 1000;
    }
    const uint8_t r = s->red * part / 256, g = s->green * part / 256, b = s->blue * part / 256;
    const uint32_t color = r << 16 | g << 8 | b;
    if (color == sent || !lightEncoder) return;
    for (int i = 0; i < LIGHTS; i++) {
        wire[3 * i] = g;
        wire[3 * i + 1] = r;
        wire[3 * i + 2] = b;
    }
    const rmt_transmit_config_t cfg = {0};
    if (rmt_tx_wait_all_done(lightChannel, 5) == ESP_OK && rmt_transmit(lightChannel, lightEncoder, wire, sizeof(wire), &cfg) == ESP_OK) sent = color;
}

static void buzzerStart(void) {
    const ledc_timer_config_t tone = {.speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_10_BIT, .timer_num = LEDC_TIMER_1, .freq_hz = 2000};
    ledc_timer_config(&tone);
    // The disc hangs between two pins that take turns, which is louder than one pin and ground
    ledc_channel_config_t c = {.speed_mode = LEDC_LOW_SPEED_MODE, .channel = LEDC_CHANNEL_1, .timer_sel = LEDC_TIMER_1, .gpio_num = CONFIG_HUB_BUZZER_GPIO};
    ledc_channel_config(&c);
    c.channel = LEDC_CHANNEL_2;
    c.gpio_num = CONFIG_HUB_BUZZER2_GPIO;
    c.duty = FULL + 1;
    c.flags.output_invert = 1;
    ledc_channel_config(&c);
}

static void tone(uint16_t hz) {
    if (hz >= 100) ledc_set_freq(LEDC_LOW_SPEED_MODE, LEDC_TIMER_1, hz);
    pwm(LEDC_CHANNEL_1, hz >= 100 ? 512 : 0);
    pwm(LEDC_CHANNEL_2, hz >= 100 ? 512 : FULL + 1);  // silent: both pins low
}

static void play(uint32_t now) {
    static struct v2HubNote list[V2_HUB_NOTES];
    static int count = 0, at = 0;
    static uint32_t until = 0;
    taskENTER_CRITICAL(&lock);
    const bool fresh = newNotes;
    if (fresh) {
        memcpy(list, notes, sizeof(list));
        count = noteCount;
        newNotes = false;
    }
    taskEXIT_CRITICAL(&lock);
    if (fresh) at = 0;
    else if (at >= count || (int32_t) (now - until) < 0) return;
    else at++;
    if (at >= count) return tone(0);
    until = now + list[at].ms;
    tone(list[at].hz);
}

// --- the two sensors -------------------------------------------------------------------------------
// Each has its own pins, and a few readings a minute, so their I2C is done by hand. Pins feed them too: they need
// less than 1 mA, and the board has too few 3V3 and GND pins for everything.
struct wires {
    gpio_num_t scl, sda;
};
static const struct wires luxWires = {CONFIG_HUB_LUX_SCL_GPIO, CONFIG_HUB_LUX_SDA_GPIO};
static const struct wires tempWires = {CONFIG_HUB_TEMP_SCL_GPIO, CONFIG_HUB_TEMP_SDA_GPIO};

static void half(void) { esp_rom_delay_us(5); }

static bool sendByte(const struct wires *w, uint8_t byte) {
    for (int i = 7; i >= 0; i--) {
        gpio_set_level(w->sda, byte >> i & 1);
        half();
        gpio_set_level(w->scl, 1);
        half();
        gpio_set_level(w->scl, 0);
    }
    gpio_set_level(w->sda, 1);
    half();
    gpio_set_level(w->scl, 1);
    half();
    const bool ack = !gpio_get_level(w->sda);
    gpio_set_level(w->scl, 0);
    return ack;
}

static uint8_t readByte(const struct wires *w, bool more) {
    uint8_t byte = 0;
    gpio_set_level(w->sda, 1);
    for (int i = 0; i < 8; i++) {
        half();
        gpio_set_level(w->scl, 1);
        half();
        byte = byte << 1 | gpio_get_level(w->sda);
        gpio_set_level(w->scl, 0);
    }
    gpio_set_level(w->sda, !more);
    half();
    gpio_set_level(w->scl, 1);
    half();
    gpio_set_level(w->scl, 0);
    gpio_set_level(w->sda, 1);
    return byte;
}

static bool begin(const struct wires *w, uint8_t address, bool reading) {
    gpio_set_level(w->sda, 1);
    gpio_set_level(w->scl, 1);
    half();
    if (!gpio_get_level(w->sda) || !gpio_get_level(w->scl)) return false;
    gpio_set_level(w->sda, 0);
    half();
    gpio_set_level(w->scl, 0);
    return sendByte(w, address << 1 | reading);
}

static void end(const struct wires *w) {
    gpio_set_level(w->sda, 0);
    half();
    gpio_set_level(w->scl, 1);
    half();
    gpio_set_level(w->sda, 1);
    half();
}

static bool sensorCommand(const struct wires *w, uint8_t address, uint8_t command) {
    const bool ok = begin(w, address, false) && sendByte(w, command);
    end(w);
    return ok;
}

static bool sensorRead(const struct wires *w, uint8_t address, uint8_t *data, int n) {
    const bool ok = begin(w, address, true);
    for (int i = 0; ok && i < n; i++) data[i] = readByte(w, i < n - 1);
    end(w);
    return ok;
}

static void sensorsStart(void) {
    const gpio_config_t power = {
        .pin_bit_mask = BIT_OF(CONFIG_HUB_LUX_VCC_GPIO) | BIT_OF(CONFIG_HUB_TEMP_VCC_GPIO) | BIT_OF(CONFIG_HUB_TEMP_GND_GPIO),
        .mode = GPIO_MODE_OUTPUT,
    };
    const gpio_config_t bus = {
        .pin_bit_mask = BIT_OF(luxWires.scl) | BIT_OF(luxWires.sda) | BIT_OF(tempWires.scl) | BIT_OF(tempWires.sda),
        .mode = GPIO_MODE_INPUT_OUTPUT_OD,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&power);
    gpio_set_level(CONFIG_HUB_TEMP_GND_GPIO, 0);
    gpio_set_level(CONFIG_HUB_LUX_VCC_GPIO, 1);
    gpio_set_level(CONFIG_HUB_TEMP_VCC_GPIO, 1);
    gpio_config(&bus);
    for (int i = 0; i < 2; i++) {
        gpio_set_level(i ? luxWires.scl : tempWires.scl, 1);
        gpio_set_level(i ? luxWires.sda : tempWires.sda, 1);
    }
}

static uint8_t crc8(const uint8_t *data) {
    uint8_t crc = 0xFF;
    for (int i = 0; i < 2; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++) crc = crc & 0x80 ? crc << 1 ^ 0x31 : crc << 1;
    }
    return crc;
}

// Asks for a measurement, and takes the one that was asked for last time
static void sensorsRead(void) {
    static bool luxOn = false, tempOn = false;
    uint16_t lux = V2_HUB_NO_LUX;
    int16_t temperature = V2_HUB_NO_TEMPERATURE;
    uint8_t humidity = 0, b[6];
    if (luxOn && sensorRead(&luxWires, LUX_ADDRESS, b, 2)) {
        const uint32_t value = (b[0] << 8 | b[1]) * 5 / 6;
        lux = value < V2_HUB_NO_LUX ? value : V2_HUB_NO_LUX - 1;
    }
    if (lux == V2_HUB_NO_LUX) luxOn = sensorCommand(&luxWires, LUX_ADDRESS, 0x01) && sensorCommand(&luxWires, LUX_ADDRESS, 0x10);  // measures on and on
    if (tempOn && sensorRead(&tempWires, TEMP_ADDRESS, b, 6) && crc8(b) == b[2] && crc8(b + 3) == b[5]) {
        temperature = (int32_t) (b[0] << 8 | b[1]) * 17500 / 65535 - 4500;
        const int h = (b[3] << 8 | b[4]) * 125 / 65535 - 6;
        humidity = h < 0 ? 0 : h > 100 ? 100 : h;
    }
    tempOn = sensorCommand(&tempWires, TEMP_ADDRESS, 0xFD);
    taskENTER_CRITICAL(&lock);
    info.lux = lux;
    info.temperature = temperature;
    info.humidity = humidity;
    taskEXIT_CRITICAL(&lock);
}

#endif

// --- the task --------------------------------------------------------------------------------------
static void newEpoch(void) {
    taskENTER_CRITICAL(&lock);
    info.epoch++;
    taskEXIT_CRITICAL(&lock);
}

#ifdef CONFIG_OEPL_SC01_PLUS
// The whole picture. It is put together here and goes to the panel at once, or one sees how it is built up
static uint8_t *frame;

static void showArea(void) {
    static int top = V2_HUB_HEIGHT, bottom = 0;  // rows that the panel does not have yet
    if (!frame) return panelArea(area.x, area.y, area.w, area.h, out);
    for (int i = 0; i < area.h; i++) {
        memcpy(frame + ((area.y + i) * V2_HUB_WIDTH + area.x) * 2, out + i * area.w * 2, area.w * 2);
    }
    if (area.y < top) top = area.y;
    if (area.y + area.h > bottom) bottom = area.y + area.h;
    if (area.packed & V2_HUB_HOLD) return;
    for (int y = top; y < bottom; y += 16) {
        const int rows = bottom - y < 16 ? bottom - y : 16;
        memcpy(out, frame + y * V2_HUB_WIDTH * 2, rows * V2_HUB_WIDTH * 2);
        panelArea(0, y, V2_HUB_WIDTH, rows, out);
    }
    top = V2_HUB_HEIGHT;
    bottom = 0;
}
#else
static void showArea(void) { panelArea(area.x, area.y, area.w, area.h, out); }
#endif

static void drawArea(void) {
    size_t have = area.packed & ~V2_HUB_HOLD, got = V2_HUB_BAND_BYTES;
    tinfl_init(unpacker);
    const tinfl_status status = tinfl_decompress(unpacker, in[!filling], &have, out, out, &got,
                                                 TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
    const bool ok = status == TINFL_STATUS_DONE && got == (size_t) area.w * area.h * 2;
    const uint16_t crc = ok ? ~esp_rom_crc16_be(0, out, got) : 0;  // as v2Crc16, but fast
    if (ok) showArea();
    taskENTER_CRITICAL(&lock);
    info.areas++;
    info.crc = crc;
    if (!ok) info.bad++;
    taskEXIT_CRITICAL(&lock);
    drawn = true;
    busy = false;
}

static void loadFlip(bool save) {
    nvs_handle_t h;
    if (nvs_open("screen", save ? NVS_READWRITE : NVS_READONLY, &h) != ESP_OK) return;
    uint8_t value = flipped;
    if (save) {
        nvs_set_u8(h, "hubflip", value);
        nvs_commit(h);
    } else if (nvs_get_u8(h, "hubflip", &value) == ESP_OK) {
        flipped = value;
    }
    nvs_close(h);
}

static void hubTask(void *arg) {
    uint32_t touched = 0;
#ifndef CONFIG_OEPL_SC01_PLUS
    uint32_t sensed = 0;
#endif
    int shownLocal = -1;
    bool started = false, running = false;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(TICK_MS));
        const uint32_t now = getMillis();
        if (answering && !running) {
            if (!started) {
                started = true;
                loadFlip(false);
                if (!panelTried && !panelBus()) {
                    ESP_LOGE(TAG, "no bus for the screen");
                    panel = NULL;
                }
                backlightStart();
#ifndef CONFIG_OEPL_SC01_PLUS
                buzzerStart();
                lightsStart();
                sensorsStart();
#endif
            }
            panelStart();
            touchMissed = 0;
            shownLocal = -1;
            running = true;
            drawn = false;
            memset(out, 0, V2_HUB_BAND_BYTES);  // its memory starts with noise
            for (int y = 0; y < V2_HUB_HEIGHT; y += 16) panelArea(0, y, V2_HUB_WIDTH, 16, out);
            panelCommand(0x29, NULL, 0);
            newEpoch();
        }
        if (!answering) running = false;
        if (busy) drawArea();
        if (!running) continue;

        static uint8_t copy[1024];
        taskENTER_CRITICAL(&lock);
        struct v2HubSet set = look;
        const bool mine = local;
        const int serial = localSerial;
        const uint32_t since = now - localSince;
        if (mine && serial != shownLocal) memcpy(copy, oled, sizeof(copy));
        taskEXIT_CRITICAL(&lock);
        const bool turn = set.flags & V2_HUB_FLIP;
        if (drawn && turn != flipped) {
            flipped = turn;
            loadFlip(true);
            panelDirection();
            newEpoch();
        }
        if (mine) {
            if (serial != shownLocal) {
                panelLocal(copy);
                shownLocal = serial;
                newEpoch();
            }
            const bool late = since > DIM_AFTER_MS;
            set = (struct v2HubSet){.flags = V2_HUB_PULSE, .backlight = late ? 20 : 140, .red = late ? 6 : 60};
        } else {
            shownLocal = -1;
        }
        backlight(set.backlight);
#ifndef CONFIG_OEPL_SC01_PLUS
        lightsShow(&set, now);
        play(now);
        if (now - sensed >= SENSOR_MS || !sensed) {
            sensed = now;
            sensorsRead();
        }
#endif
        if (now - touched >= TOUCH_MS) {
            touched = now;
            touchRead();
        }
    }
}

// --- for screen.c ----------------------------------------------------------------------------------
void hubInit(void) {
    const gpio_config_t io = {.pin_bit_mask = BIT_OF(TOUCH_RST_GPIO), .mode = GPIO_MODE_OUTPUT};
    gpio_config(&io);
    gpio_set_level(TOUCH_RST_GPIO, 0);
    esp_rom_delay_us(5000);
    gpio_set_level(TOUCH_RST_GPIO, 1);  // it answers about 0.3 s later
}

bool hubSearch(i2c_master_bus_handle_t bus) {
    if (answering || i2c_master_probe(bus, TOUCH_ADDRESS, 20) != ESP_OK) return answering;
    if (!touchDev) {
        const i2c_device_config_t cfg = {.dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = TOUCH_ADDRESS, .scl_speed_hz = 400000};
        if (i2c_master_bus_add_device(bus, &cfg, &touchDev) != ESP_OK) return false;
    }
    const uint8_t awake[] = {0x86, 0x00};  // no slow mode, which would miss short touches
    i2c_master_transmit(touchDev, awake, sizeof(awake), 20);
    wanted = true;
    if (!opened) return false;  // the main loop makes room for it first
    answering = true;
    return true;
}

bool hubPresent(void) { return answering; }
bool hubHasPicture(void) { return drawn; }
bool hubWithoutRadio(void) { return look.flags & V2_HUB_NO_RADIO; }

void hubLocal(const uint8_t *picture) {
    taskENTER_CRITICAL(&lock);
    if (picture && (!local || memcmp(oled, picture, sizeof(oled)))) {
        if (!local) localSince = getMillis();
        memcpy(oled, picture, sizeof(oled));
        localSerial = (localSerial + 1) & 0x7F;
    }
    local = picture != NULL;
    taskEXIT_CRITICAL(&lock);
}

// --- for the main loop -----------------------------------------------------------------------------
static bool hubOpen(void) {
    if (opened) return true;
    if (openTries >= OPEN_TRIES) return false;
    openTries++;
    // Pictures for tags take all the memory at the start; some of that is given back here
    if (!cacheRelease(openTries == 1 ? OPEN_HEAP : heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT) + 16 * 1024)) return false;
    for (int i = 0; i < 2; i++) {
        if (!in[i]) in[i] = heap_caps_malloc(V2_HUB_PACKED_MAX, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    }
    if (!out) out = heap_caps_malloc(V2_HUB_BAND_BYTES, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
    if (!unpacker) unpacker = heap_caps_malloc(sizeof(*unpacker), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
#ifdef CONFIG_OEPL_SC01_PLUS
    if (!frame) frame = heap_caps_calloc(1, V2_HUB_WIDTH * V2_HUB_HEIGHT * 2, MALLOC_CAP_SPIRAM);  // it works without, too
#endif
    if (!touches) touches = xQueueCreate(8, sizeof(struct v2HubTouch));
    if (!in[0] || !in[1] || !out || !unpacker || !touches) return false;
    if (xTaskCreatePinnedToCore(hubTask, "hub", 4096, NULL, 1, &task, portNUM_PROCESSORS - 1) != pdPASS) return false;
    opened = true;
    ESP_LOGW(TAG, "ready, %u KB left for pictures", cacheKb());
    return true;
}

static void refuse(struct v2Reply *reply, uint8_t code) {
    reply->type    = V2_NAK;
    reply->len     = 1;
    reply->data[0] = code;
}

bool hubRequest(uint8_t type, const uint8_t *payload, size_t len, struct v2Reply *reply) {
    switch (type) {
        case V2_HUB_INFO: {
            taskENTER_CRITICAL(&lock);
            info.present = answering;
            memcpy(reply->data, &info, sizeof(info));
            taskEXIT_CRITICAL(&lock);
            reply->len = sizeof(info);
            return true;
        }
        case V2_HUB_DATA: {
            const struct v2HubData *d = (const struct v2HubData *) payload;
            if (len <= sizeof(*d)) refuse(reply, V2_NAK_BAD_LENGTH);
            else if (d->offset + len - sizeof(*d) > V2_HUB_PACKED_MAX) refuse(reply, V2_NAK_INVALID_PARAM);
            else if (!hubOpen()) refuse(reply, V2_NAK_NO_CACHE_SPACE);
            else memcpy(in[filling] + d->offset, d->bytes, len - sizeof(*d));
            return true;
        }
        case V2_HUB_DRAW: {
            const struct v2HubDraw *d = (const struct v2HubDraw *) payload;
            if (len < sizeof(*d)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
            } else if (!opened || !d->w || !d->h || d->w > V2_HUB_WIDTH || d->h > V2_HUB_HEIGHT || d->x + d->w > V2_HUB_WIDTH ||
                       d->y + d->h > V2_HUB_HEIGHT || (uint32_t) d->w * d->h > PIXELS || (d->packed & ~V2_HUB_HOLD) > V2_HUB_PACKED_MAX) {
                refuse(reply, V2_NAK_INVALID_PARAM);
            } else if (busy) {
                refuse(reply, V2_NAK_BUSY);
            } else {
                area = *d;
                filling = !filling;
                busy = true;
                xTaskNotifyGive(task);
            }
            return true;
        }
        case V2_HUB_SET:
            if (len < sizeof(look)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
                return true;
            }
            taskENTER_CRITICAL(&lock);
            memcpy(&look, payload, sizeof(look));
            taskEXIT_CRITICAL(&lock);
            return true;
        case V2_HUB_BEEP:
            if (len % sizeof(struct v2HubNote) || len > sizeof(notes)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
                return true;
            }
            taskENTER_CRITICAL(&lock);
            memcpy(notes, payload, len);
            noteCount = len / sizeof(struct v2HubNote);
            newNotes = true;
            taskEXIT_CRITICAL(&lock);
            return true;
#ifdef CONFIG_FREERTOS_GENERATE_RUN_TIME_STATS
        case V2_HUB_STATS: {
            const uint32_t chip = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
            const struct v2HubStats s = {
                .us = portGET_RUN_TIME_COUNTER_VALUE(),
                .idleUs = {ulTaskGetIdleRunTimeCounterForCore(0), ulTaskGetIdleRunTimeCounterForCore(1)},
                .ram = heap_caps_get_total_size(chip),
                .ramFree = heap_caps_get_free_size(chip),
                .ramLowest = heap_caps_get_minimum_free_size(chip),
                .extra = heap_caps_get_total_size(MALLOC_CAP_SPIRAM),
                .extraFree = heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
                .picturesKb = cacheKb(),
                .picturesUsedKb = cacheUsedKb(),
                .mainStack = uxTaskGetStackHighWaterMark(NULL),
                .hubStack = task ? uxTaskGetStackHighWaterMark(task) : 0,
            };
            memcpy(reply->data, &s, sizeof(s));
            reply->len = sizeof(s);
            return true;
        }
#endif
    }
    return false;
}

void hubPoll(void) {
    if (wanted && !opened) hubOpen();
    struct v2HubTouch t;
    while (opened && xQueueReceive(touches, &t, 0)) v2QueueEvent(V2_HUB_TOUCH, &t, sizeof(t), true);
}
