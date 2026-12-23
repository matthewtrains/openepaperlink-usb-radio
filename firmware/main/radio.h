#pragma once

// Sub-GHz only version of OpenEPaperLink's radio.h: the ESP32-S3 has no 802.15.4 (2.4 GHz) radio.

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
int8_t commsRxUnencrypted(uint8_t *data);
