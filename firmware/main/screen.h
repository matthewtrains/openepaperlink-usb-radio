#pragma once

// Optional 0.96" OLED (SSD1306, 128 x 64, I2C). The computer draws the picture and sends it, so what
// the screen shows can change without new firmware. Only three pictures are drawn here, for when there
// is no computer to do it: starting, no server and radio error.
//
// A task of low priority talks to the screen, on the second core if there is one, so tags are answered on time with or without one.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SCREEN_BYTES (128 * 64 / 8)  // 8 rows of 128 columns, bit 0 at the top, as the SSD1306 has it

void screenInit(void);  // after the radio, before cacheInit
bool screenPresent(void);
uint8_t screenAddress(void);
void screenLink(bool up);  // whether a computer is connected; call it every loop pass

bool screenData(uint16_t offset, const uint8_t *data, size_t len);  // part of the next picture
void screenShow(uint8_t flags, uint8_t contrast);                   // shows it; flags: V2_SCREEN_*
void screenRead(uint16_t offset, uint8_t *out, size_t len);         // what is on the screen now
