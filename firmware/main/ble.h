#pragma once

// Bluetooth for the computer (V2_CAP_BLE): hears tags' advertisements and holds one connection at a
// time. It knows nothing about pictures; the protocols of the tags are in host/bletags.py.
// UNTESTED on real tags.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "v2link.h"

// Nothing of it runs before the computer switches it on: a radio without Bluetooth tags behaves as if it were not there
bool bleRequest(uint8_t type, const uint8_t *payload, size_t len, struct v2Reply *reply);  // false: not for Bluetooth
void blePoll(bool linked);  // call every loop pass; linked: the computer is there
