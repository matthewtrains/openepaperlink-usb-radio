// The 2.4 GHz (IEEE 802.15.4) radio of an ESP32-C6 and the optional CC1101 next to it, instead of radio.c. From radio.c of
// OpenEPaperLink's ESP32-C6 firmware. UNTESTED on real tags.

#include "radio.h"

#include <string.h>

#include "SubGigRadio.h"
#include "esp_err.h"
#include "esp_ieee802154.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "freertos/queue.h"
#include "proto.h"

static const char *TAG = "RADIO24";

#define TX_STUCK_US 50000  // a frame takes 4 ms at most

uint8_t mSelfMac[8];
TaskHandle_t radioWakeTask = NULL;
int64_t lastRxAgeUs = 0;  // age of the frame commsRxUnencrypted() returned last, from its start
int64_t lastRxSfdUs = 0;
int8_t lastRxRssi = 0;
uint8_t lastRxLqi = 0;
uint32_t radioRxFrames = 0;
uint32_t radioTxFrames = 0;

static QueueHandle_t rxQueue;
static volatile bool transmitting = false;
static int64_t txStartedUs = 0;
static uint8_t curChannel = 0;  // 0: off

struct rxItem {
    int64_t sfdTime;
    int8_t rssi;
    uint8_t lqi;
    uint8_t frame[128];  // length byte, then up to 127 bytes
};

// The callbacks run in the radio interrupt: no logging per frame here
void esp_ieee802154_receive_done(uint8_t *frame, esp_ieee802154_frame_info_t *info) {
    BaseType_t woken = pdFALSE;
    static struct rxItem item;
    if (frame[0] >= 2 && frame[0] < sizeof(item.frame)) {
        item.sfdTime = info->timestamp;
        item.rssi = info->rssi;
        item.lqi = info->lqi;
        memcpy(item.frame, frame, frame[0] + 1);
        xQueueSendFromISR(rxQueue, &item, &woken);
        if (radioWakeTask) vTaskNotifyGiveFromISR(radioWakeTask, &woken);
    }
    esp_ieee802154_receive_handle_done(frame);
    portYIELD_FROM_ISR_ARG(woken);
}

// Both wake the main loop, which sends a block one frame at a time
static void txFinished(void) {
    BaseType_t woken = pdFALSE;
    transmitting = false;
    if (radioWakeTask) vTaskNotifyGiveFromISR(radioWakeTask, &woken);
    portYIELD_FROM_ISR_ARG(woken);
}

void esp_ieee802154_transmit_failed(const uint8_t *frame, esp_ieee802154_tx_error_t error) { txFinished(); }

void esp_ieee802154_transmit_done(const uint8_t *frame, const uint8_t *ack, esp_ieee802154_frame_info_t *info) {
    if (ack != NULL) esp_ieee802154_receive_handle_done(ack);
    txFinished();
}

void radio_init(void) {
    rxQueue = xQueueCreate(32, sizeof(struct rxItem));
    configASSERT(rxQueue);
    ESP_ERROR_CHECK(esp_ieee802154_enable());
    esp_ieee802154_set_panid(PROTO_PAN_ID);
    esp_ieee802154_set_promiscuous(false);
    esp_ieee802154_set_coordinator(false);
    esp_ieee802154_set_pending_mode(ESP_IEEE802154_AUTO_PENDING_ZIGBEE);

    // The driver wants the address least significant byte first, as it goes over the air
    uint8_t mac[8];
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_IEEE802154));
    for (int i = 0; i < 8; i++) mSelfMac[7 - i] = mac[i];
    esp_ieee802154_set_extended_address(mSelfMac);
    esp_ieee802154_set_short_address(0xFFFE);
    esp_ieee802154_set_rx_when_idle(true);
    esp_ieee802154_sleep();  // until the computer chooses a channel
}

bool radioTxBusy(void) {
    if (transmitting && esp_timer_get_time() - txStartedUs > TX_STUCK_US) {
        ESP_LOGW(TAG, "a frame was never finished");
        transmitting = false;
        esp_ieee802154_receive();
    }
    return transmitting;
}

bool radioTx(uint8_t *packet) {
    static uint8_t txBuffer[128];
    if (((const struct MacFrameNormal *) (packet + 1))->pan == PROTO_PAN_ID_SUBGHZ) {
        if (SubGig_radioTx(packet) != SUBGIG_ERR_NONE) return false;  // returns after the frame is sent
        radioTxFrames++;
        return true;
    }
    if (!curChannel) return false;
    while (radioTxBusy()) {
    }
    // Only now: the radio reads this buffer while it sends the frame before
    memcpy(txBuffer, packet, packet[0]);  // the length counts the 2 CRC bytes, which the radio adds
    transmitting = true;
    txStartedUs = esp_timer_get_time();
    if (esp_ieee802154_transmit(txBuffer, false) != ESP_OK) {
        transmitting = false;
        return false;
    }
    radioTxFrames++;
    return true;
}

void radioSetChannel(uint8_t channel) {
    while (radioTxBusy()) {
    }
    curChannel = channel;
    if (channel) {
        esp_ieee802154_set_channel(channel);
        esp_ieee802154_receive();
    } else {
        esp_ieee802154_sleep();
    }
}

static int8_t subGhzRx(uint8_t *data) {
    if (!gSubGigData.Enabled) return 0;
    const int8_t ret = SubGig_commsRxUnencrypted(data);
    if (ret <= 0) return 0;
    lastRxAgeUs = 0;  // read right after its interrupt
    lastRxSfdUs = esp_timer_get_time();
    radioRxFrames++;
    return ret;
}

int8_t commsRxUnencrypted(uint8_t *data) {
    static struct rxItem item;
    if (xQueueReceive(rxQueue, &item, 0) != pdTRUE) return subGhzRx(data);
    lastRxAgeUs = esp_timer_get_time() - item.sfdTime;
    lastRxSfdUs = item.sfdTime;
    lastRxRssi = item.rssi;
    lastRxLqi = item.lqi;
    radioRxFrames++;
    memcpy(data, &item.frame[1], item.frame[0]);
    return item.frame[0] - 2;
}
