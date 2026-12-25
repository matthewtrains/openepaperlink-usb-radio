#pragma once

// The radio that talks to the tags: radio.c is the CC1101 (sub-GHz) on an ESP32-S3, radio24.c the
// ESP32-C6's own 802.15.4 (2.4 GHz), and a CC1101 if it has one.

#include <stdbool.h>
#include <stdint.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define RAW_PKT_PADDING 2
extern uint8_t mSelfMac[8];
extern TaskHandle_t radioWakeTask;
extern int64_t lastRxAgeUs;
extern int64_t lastRxSfdUs;
extern int8_t lastRxRssi;
extern uint8_t lastRxLqi;
extern uint32_t radioRxFrames;
extern uint32_t radioTxFrames;

void radio_init(void);
bool radioTx(uint8_t *packet);
bool radioTxBusy(void);
void radioSetChannel(uint8_t channel);  // radio24.c only; 0 is off
int8_t commsRxUnencrypted(uint8_t *data);
