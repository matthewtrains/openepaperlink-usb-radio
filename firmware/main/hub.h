#pragma once

// Optional 3.5" color touchscreen (ST7796 and FT6336U, 480 x 320) with a light bar, a buzzer, a light sensor and
// a temperature sensor, only for an ESP32-S3. See the folder hub. Or the same screen as part of a WT32-SC01 Plus,
// without the rest: see the folder hub-sc01. UNTESTED on real parts.
//
// The computer draws the pages and sends the areas that changed, packed with zlib. Only what screen.c draws
// without a computer is made here. Nothing but the touch controller's reset pin is driven until that controller
// has answered, so a radio without this screen does not notice any of it.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "driver/i2c_master.h"
#include "v2link.h"

#ifdef CONFIG_IDF_TARGET_ESP32S3
#define HAVE_HUB 1

void hubInit(void);
bool hubSearch(i2c_master_bus_handle_t bus);  // screen.c calls it until it finds one
bool hubPresent(void);
bool hubHasPicture(void);                     // the computer has drawn something
bool hubWithoutRadio(void);                   // the computer knows that the CC1101 is missing, and draws anyway
void hubLocal(const uint8_t *oled);           // a picture for the small screen to show large; NULL = the computer's turn

// for the main loop
bool hubRequest(uint8_t type, const uint8_t *payload, size_t len, struct v2Reply *reply);
void hubPoll(void);
#endif
