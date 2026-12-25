#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "v2link.h"

// New firmware over the cable (V2_FW_*, see oepl-radio-v2.h)

uint16_t updateVersion(void);  // of the running firmware
bool updateRequest(uint8_t type, const uint8_t *payload, size_t len, struct v2Reply *reply);  // false: not one of these
void updatePoll(void);
