#include "second_uart.h"

#include <stdarg.h>
#include <stdio.h>

#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "freertos/task.h"
#include "radio.h"
#include "sdkconfig.h"

#ifdef CONFIG_OEPL_LINK_USB
#include "driver/usb_serial_jtag.h"
#else
#include "driver/uart.h"
#define LINK_UART UART_NUM_0
#endif

#define RX_BUF_SIZE 4096
#define TX_BUF_SIZE 4096

volatile uint32_t uartOverflows = 0;
static StreamBufferHandle_t rxStream;

// Moves received bytes to the main loop and wakes it, so it does not wait for its next poll
static void linkRxTask(void *arg) {
    static uint8_t buf[512];
    for (;;) {
#ifdef CONFIG_OEPL_LINK_USB
        int n = usb_serial_jtag_read_bytes(buf, sizeof(buf), portMAX_DELAY);
#else
        // block for one byte, then take whatever else has arrived
        int n = uart_read_bytes(LINK_UART, buf, 1, portMAX_DELAY);
        size_t more = 0;
        if (n == 1 && uart_get_buffered_data_len(LINK_UART, &more) == ESP_OK && more) {
            if (more > sizeof(buf) - 1) more = sizeof(buf) - 1;
            int m = uart_read_bytes(LINK_UART, buf + 1, more, 0);
            if (m > 0) n += m;
        }
#endif
        if (n <= 0) continue;
        if (xStreamBufferSend(rxStream, buf, n, 0) != (size_t) n) uartOverflows++;
        if (radioWakeTask) xTaskNotifyGive(radioWakeTask);
    }
}

void init_second_uart(void) {
    rxStream = xStreamBufferCreate(RX_BUF_SIZE, 1);
    configASSERT(rxStream);
#ifdef CONFIG_OEPL_LINK_USB
    usb_serial_jtag_driver_config_t cfg = {
        .tx_buffer_size = TX_BUF_SIZE,
        .rx_buffer_size = RX_BUF_SIZE,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&cfg));
#else
    ESP_ERROR_CHECK(uart_driver_install(LINK_UART, RX_BUF_SIZE, TX_BUF_SIZE, 0, NULL, 0));
    uart_switch_speed(115200);
#endif
    xTaskCreate(linkRxTask, "link_rx", 3072, NULL, 12, NULL);
}

void uart_switch_speed(int baudrate) {
#ifndef CONFIG_OEPL_LINK_USB
    uart_config_t cfg = {
        .baud_rate = baudrate,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_param_config(LINK_UART, &cfg));
#endif
}

void uartWaitTxDone(void) {
#ifdef CONFIG_OEPL_LINK_USB
    usb_serial_jtag_wait_tx_done(pdMS_TO_TICKS(20));
#else
    uart_wait_tx_done(LINK_UART, pdMS_TO_TICKS(20));
#endif
}

void uartWrite(const uint8_t *data, size_t len) {
#ifdef CONFIG_OEPL_LINK_USB
    // Never wait: with no program reading the port the buffer fills, and tags must still be answered
    usb_serial_jtag_write_bytes(data, len, 0);
#else
    uart_write_bytes(LINK_UART, data, len);
#endif
}

int uartRead(uint8_t *buf, int max) { return (int) xStreamBufferReceive(rxStream, buf, max, 0); }

void uartFlushInput(void) {
    uint8_t tmp[64];
    while (uartRead(tmp, sizeof(tmp)) > 0) {
    }
}

void uart_printf(const char *format, ...) {
    char buffer[128];
    va_list args;
    va_start(args, format);
    int len = vsnprintf(buffer, sizeof(buffer), format, args);
    va_end(args);
    if (len < 0) return;
    if (len >= (int) sizeof(buffer)) len = sizeof(buffer) - 1;
    uartWrite((const uint8_t *) buffer, len);
}
