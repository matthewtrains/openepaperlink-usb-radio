#include "radio.h"

#include "SubGigRadio.h"
#include "esp_err.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "proto.h"

uint8_t mSelfMac[8];
TaskHandle_t radioWakeTask = NULL;  // main loop task; woken by radio frames and serial data
int64_t lastRxAgeUs = 0;
int64_t lastRxSfdUs = 0;
int8_t lastRxRssi = 0;
uint8_t lastRxLqi = 0;
uint32_t radioRxFrames = 0;
uint32_t radioTxFrames = 0;

void radio_init(void) {
    // The 8-byte address tags know this radio by, made from the chip's own 6-byte MAC (EUI-64),
    // least significant byte first as it goes over the air.
    uint8_t mac[6];
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
    const uint8_t eui[8] = {mac[0], mac[1], mac[2], 0xFF, 0xFE, mac[3], mac[4], mac[5]};
    for (int i = 0; i < 8; i++) mSelfMac[7 - i] = eui[i];
}

bool radioTx(uint8_t *packet) {
    const struct MacFrameNormal *txHeader = (const struct MacFrameNormal *) (packet + 1);
    if (txHeader->pan != PROTO_PAN_ID_SUBGHZ) return false;  // no 2.4 GHz radio here
    if (SubGig_radioTx(packet) != SUBGIG_ERR_NONE) return false;
    radioTxFrames++;  // counts frames that really went out
    return true;
}

bool radioTxBusy(void) { return false; }  // SubGig_radioTx() returns after the frame is sent

int8_t commsRxUnencrypted(uint8_t *data) {
    if (!gSubGigData.Enabled) return 0;
    const int8_t ret = SubGig_commsRxUnencrypted(data);
    if (ret <= 0) return 0;
    lastRxAgeUs = 0;  // read right after its interrupt
    lastRxSfdUs = esp_timer_get_time();
    radioRxFrames++;
    return ret;
}
