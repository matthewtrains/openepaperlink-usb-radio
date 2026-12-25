// Stores new firmware next to the running one and starts it. Until the computer says that it works (V2_FW_KEEP),
// it is on trial: any restart, or KEEP_WITHIN_MS without that word, brings the old one back.
#include "update.h"

#include <stdlib.h>
#include <string.h>

#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "oepl-radio-v2.h"
#include "utils.h"

static const char *TAG = "UPDATE";

#define KEEP_WITHIN_MS (5 * 60000UL)  // long enough for the computer to restart its container
#define RESTART_AFTER_MS 300          // so that the answer still gets out

static const esp_partition_t *target;
static esp_ota_handle_t       handle;
static bool                   receiving = false;
static uint32_t               size, written;
static uint32_t               restartAt = 0;
static volatile uint32_t      keepWithinMs = KEEP_WITHIN_MS;  // the emulator test shortens it

uint16_t updateVersion(void) { return atoi(esp_app_get_description()->version); }

static bool onTrial(void) {
    static int8_t known = -1;
    if (known == 0) return false;  // it never comes back within a run
    esp_ota_img_states_t state;
    known = esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK && state == ESP_OTA_IMG_PENDING_VERIFY;
    return known;
}

static void refuse(struct v2Reply *reply, uint8_t code) {
    reply->type    = V2_NAK;
    reply->len     = 1;
    reply->data[0] = code;
}

static void drop(void) {
    if (receiving) esp_ota_abort(handle);
    receiving = false;
}

// The same program for the same kind of board, such as "41-usb" for "40-usb"
static bool fits(void) {
    esp_app_desc_t        next;
    const esp_app_desc_t *mine = esp_app_get_description();
    if (esp_ota_get_partition_description(target, &next) != ESP_OK) return false;
    next.version[sizeof(next.version) - 1] = 0;
    const char *a = strchr(next.version, '-'), *b = strchr(mine->version, '-');
    return strncmp(next.project_name, mine->project_name, sizeof(next.project_name)) == 0 && a && b && strcmp(a, b) == 0;
}

bool updateRequest(uint8_t type, const uint8_t *payload, size_t len, struct v2Reply *reply) {
    switch (type) {
        case V2_FW_INFO: {
            struct v2FwInfo info = {.onTrial = onTrial()};
            strlcpy(info.version, esp_app_get_description()->version, sizeof(info.version));
            memcpy(reply->data, &info, sizeof(info));
            reply->len = sizeof(info);
            return true;
        }
        case V2_FW_BEGIN: {
            const struct v2FwBegin *b = (const struct v2FwBegin *) payload;
            drop();
            target = esp_ota_get_next_update_partition(NULL);
            if (len < sizeof(*b)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
            } else if (!target || b->size == 0 || b->size > target->size) {
                refuse(reply, V2_NAK_INVALID_PARAM);
            } else if (restartAt || onTrial() || esp_ota_begin(target, OTA_WITH_SEQUENTIAL_WRITES, &handle) != ESP_OK) {
                refuse(reply, V2_NAK_BUSY);
            } else {
                receiving = true;
                size      = b->size;
                written   = 0;
            }
            return true;
        }
        case V2_FW_DATA: {
            const struct v2FwData *d = (const struct v2FwData *) payload;
            if (len <= sizeof(*d)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
                return true;
            }
            const uint32_t n = len - sizeof(*d);
            if (!receiving || d->offset != written || n > size - written) {
                refuse(reply, V2_NAK_INVALID_PARAM);
            } else if (esp_ota_write(handle, d->bytes, n) != ESP_OK) {
                drop();
                refuse(reply, V2_NAK_INVALID_PARAM);
            } else {
                written += n;
            }
            return true;
        }
        case V2_FW_END:
            if (!receiving || written != size) {
                drop();
                refuse(reply, V2_NAK_INVALID_PARAM);
                return true;
            }
            receiving = false;
            // the first call checks the checksum and the kind of chip
            if (esp_ota_end(handle) != ESP_OK || !fits() || esp_ota_set_boot_partition(target) != ESP_OK) {
                ESP_LOGE(TAG, "not usable");
                refuse(reply, V2_NAK_INVALID_PARAM);
                return true;
            }
            restartAt = getMillis() + RESTART_AFTER_MS;
            if (!restartAt) restartAt = 1;
            return true;
        case V2_FW_KEEP:
            if (onTrial() && esp_ota_mark_app_valid_cancel_rollback() != ESP_OK) refuse(reply, V2_NAK_BUSY);
            return true;
        default:
            return false;
    }
}

void updatePoll(void) {
    const uint32_t now = getMillis();
    if (restartAt && (int32_t) (now - restartAt) >= 0) esp_restart();
    if (now > keepWithinMs && onTrial()) {
        ESP_LOGE(TAG, "nobody said that this version works, going back");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}
