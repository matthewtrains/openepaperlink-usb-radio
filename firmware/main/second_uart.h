#pragma once

// Serial link to the computer. Same interface as OpenEPaperLink's second_uart.h, but the bytes go
// over the S3's own USB port (or UART0, for boards with only a USB-serial chip).

#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>

void init_second_uart(void);
void uart_switch_speed(int baudrate);  // no effect on USB
void uartWaitTxDone(void);

void uartWrite(const uint8_t *data, size_t len);
int uartRead(uint8_t *buf, int max);  // what is buffered, without waiting
void uartFlushInput(void);
extern volatile uint32_t uartOverflows;

void uart_printf(const char *format, ...);

#define pr uart_printf
