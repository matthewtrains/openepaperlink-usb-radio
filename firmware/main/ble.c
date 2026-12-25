#include "ble.h"

#include <string.h>

#include "blockcache.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"
#include "radio.h"

static const char *TAG = "BLE";

#define CONNECT_TIMEOUT_MS 30000
#define ADV_REPEAT_US 15000000LL  // an advertising tag is reported at most this often
#define ADV_TAGS 48
#define EVENTS 16
#define MTU 255
#define CCCD 0x2902
#define HEAP_NEEDED (140 * 1024)  // for the controller, the host and what was free before

// The Bluetooth task puts events here and the main loop passes them on: v2link.c belongs to that loop
struct bleEvent {
    uint8_t type;
    uint8_t len;
    uint8_t data[V2_BLE_NOTIFY_MAX];
};
static QueueHandle_t events;

static enum { IDLE, CONNECTING, CONNECTED } link = IDLE;
static enum { NOT_STARTED, STARTED, FAILED } stack = NOT_STARTED;
static volatile bool ready = false;    // the Bluetooth stack has started
static volatile bool usable = false;   // connected, and everything the computer asked for was found
static bool scanning = false;          // what the computer wants
static struct v2BleScan scanConfig;
static struct v2BleConnect target;
static uint16_t conn = BLE_HS_CONN_HANDLE_NONE;
static uint16_t serviceStart, serviceEnd;
static uint16_t ctrlHandle, ctrlEnd, dataHandle, cccdHandle;
static bool ctrlIndicates;
static int failure;  // why the connection is being closed

static struct {
    uint8_t addr[6];
    int64_t reported;
} seen[ADV_TAGS];

static int onGap(struct ble_gap_event *event, void *arg);

static void put(uint8_t type, const void *data, size_t len) {
    struct bleEvent e = {.type = type, .len = len};
    if (len > sizeof(e.data)) return;
    memcpy(e.data, data, len);
    if (type == V2_BLE_ADV && uxQueueSpacesAvailable(events) < EVENTS / 2) return;  // leave room for the others
    if (xQueueSend(events, &e, 0) != pdTRUE) ESP_LOGW(TAG, "event %02X lost", type);
    if (radioWakeTask) xTaskNotifyGive(radioWakeTask);
}

static void putState(uint8_t state, int reason, uint16_t mtu) {
    const struct v2BleState s = {.state = state, .reason = (int16_t) reason, .mtu = mtu};
    put(V2_BLE_STATE, &s, sizeof(s));
}

// --- hearing tags -------------------------------------------------------------------------------

static bool dueForReport(const uint8_t *addr) {
    const int64_t now = esp_timer_get_time();
    int oldest = 0;
    for (int i = 0; i < ADV_TAGS; i++) {
        if (seen[i].reported && !memcmp(seen[i].addr, addr, 6)) {
            if (now - seen[i].reported < ADV_REPEAT_US) return false;
            seen[i].reported = now;
            return true;
        }
        if (seen[i].reported < seen[oldest].reported) oldest = i;
    }
    memcpy(seen[oldest].addr, addr, 6);
    seen[oldest].reported = now;
    return true;
}

static void onAdvertisement(const struct ble_gap_disc_desc *d) {
    struct ble_hs_adv_fields f;
    if (ble_hs_adv_parse_fields(&f, d->data, d->length_data) != 0 || f.mfg_data_len < 3) return;
    const uint16_t company = f.mfg_data[0] | f.mfg_data[1] << 8;
    if (company != V2_BLE_COMPANY_OEPL && !(company == V2_BLE_COMPANY_GICISKY && f.mfg_data_len == 7)) return;
    if (!dueForReport(d->addr.val)) return;
    uint8_t buf[sizeof(struct v2BleAdv) + V2_BLE_ADV_MAX];
    struct v2BleAdv *a = (struct v2BleAdv *) buf;
    const size_t n = f.mfg_data_len > V2_BLE_ADV_MAX ? V2_BLE_ADV_MAX : f.mfg_data_len;
    memcpy(a->addr, d->addr.val, 6);
    a->addrType = d->addr.type;
    a->rssi = d->rssi;
    memcpy(a->data, f.mfg_data, n);
    put(V2_BLE_ADV, buf, sizeof(*a) + n);
}

// Listens only a part of the time: the 2.4 GHz radio of the other tags is the same one
static int startScan(void) {
    if (!ready || ble_gap_disc_active()) return 0;
    uint8_t own;
    int rc = ble_hs_id_infer_auto(0, &own);
    if (rc) return rc;
    const struct ble_gap_disc_params p = {
        .itvl = BLE_GAP_SCAN_ITVL_MS(scanConfig.intervalMs),
        .window = BLE_GAP_SCAN_WIN_MS(scanConfig.windowMs),
        .passive = 1,
    };
    return ble_gap_disc(own, BLE_HS_FOREVER, &p, onGap, NULL);
}

// --- a connection -------------------------------------------------------------------------------

static void giveUp(int reason) {
    if (!failure) failure = reason ? reason : BLE_HS_EUNKNOWN;
    ESP_LOGW(TAG, "connection failed: %d", failure);
    ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
}

static int onSubscribed(uint16_t handle, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg) {
    if (error->status) {
        giveUp(error->status);
        return 0;
    }
    usable = true;
    putState(V2_BLE_READY, 0, ble_att_mtu(handle));
    return 0;
}

static int onDescriptor(uint16_t handle, const struct ble_gatt_error *error, uint16_t chr, const struct ble_gatt_dsc *dsc, void *arg) {
    if (error->status == 0) {
        if (ble_uuid_u16(&dsc->uuid.u) == CCCD && !cccdHandle) cccdHandle = dsc->handle;
        return 0;
    }
    if (error->status != BLE_HS_EDONE) {
        giveUp(error->status);
    } else if (!cccdHandle) {
        giveUp(BLE_HS_ENOENT);
    } else {
        const uint8_t on[2] = {ctrlIndicates ? 2 : 1, 0};
        const int rc = ble_gattc_write_flat(handle, cccdHandle, on, sizeof(on), onSubscribed, NULL);
        if (rc) giveUp(rc);
    }
    return 0;
}

static int onCharacteristic(uint16_t handle, const struct ble_gatt_error *error, const struct ble_gatt_chr *chr, void *arg) {
    if (error->status == 0) {
        const uint16_t uuid = ble_uuid_u16(&chr->uuid.u);
        // the descriptors of the control characteristic end where the next one starts
        if (ctrlHandle && chr->def_handle > ctrlHandle && chr->def_handle - 1 < ctrlEnd) ctrlEnd = chr->def_handle - 1;
        if (uuid == target.ctrl && !ctrlHandle) {
            ctrlHandle = chr->val_handle;
            ctrlEnd = serviceEnd;
            ctrlIndicates = !(chr->properties & BLE_GATT_CHR_PROP_NOTIFY);
        } else if (target.data && uuid == target.data) {
            dataHandle = chr->val_handle;
        }
        return 0;
    }
    if (error->status != BLE_HS_EDONE) {
        giveUp(error->status);
    } else if (!ctrlHandle || (target.data && !dataHandle)) {
        giveUp(BLE_HS_ENOENT);
    } else {
        const int rc = ble_gattc_disc_all_dscs(handle, ctrlHandle, ctrlEnd, onDescriptor, NULL);
        if (rc) giveUp(rc);
    }
    return 0;
}

static int onService(uint16_t handle, const struct ble_gatt_error *error, const struct ble_gatt_svc *service, void *arg) {
    if (error->status == 0) {
        serviceStart = service->start_handle;
        serviceEnd = service->end_handle;
        return 0;
    }
    if (error->status != BLE_HS_EDONE) {
        giveUp(error->status);
    } else if (!serviceStart) {
        giveUp(BLE_HS_ENOENT);
    } else {
        const int rc = ble_gattc_disc_all_chrs(handle, serviceStart, serviceEnd, onCharacteristic, NULL);
        if (rc) giveUp(rc);
    }
    return 0;
}

static int onMtu(uint16_t handle, const struct ble_gatt_error *error, uint16_t mtu, void *arg) {
    if (error->status) {
        giveUp(error->status);
        return 0;
    }
    const ble_uuid16_t uuid = BLE_UUID16_INIT(target.service);
    const int rc = ble_gattc_disc_svc_by_uuid(handle, &uuid.u, onService, NULL);
    if (rc) giveUp(rc);
    return 0;
}

static int onWritten(uint16_t handle, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg) {
    const struct v2BleWritten w = {.status = (int16_t) error->status};
    put(V2_BLE_WRITTEN, &w, sizeof(w));
    return 0;
}

static void ended(int reason) {
    link = IDLE;
    usable = false;
    conn = BLE_HS_CONN_HANDLE_NONE;
    putState(V2_BLE_CLOSED, failure ? failure : reason, 0);
}

static int onGap(struct ble_gap_event *event, void *arg) {
    switch (event->type) {
        case BLE_GAP_EVENT_DISC:
            onAdvertisement(&event->disc);
            break;
        case BLE_GAP_EVENT_CONNECT:
            if (event->connect.status) {
                ended(event->connect.status);
                break;
            }
            conn = event->connect.conn_handle;
            link = CONNECTED;
            const int rc = ble_gattc_exchange_mtu(conn, onMtu, NULL);
            if (rc) giveUp(rc);
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            ended(event->disconnect.reason);
            break;
        case BLE_GAP_EVENT_NOTIFY_RX: {
            if (event->notify_rx.attr_handle != ctrlHandle) break;
            uint8_t buf[V2_BLE_NOTIFY_MAX];
            uint16_t n = 0;
            if (ble_hs_mbuf_to_flat(event->notify_rx.om, buf, sizeof(buf), &n) == 0) put(V2_BLE_NOTIFY, buf, n);
            break;
        }
        default:
            break;
    }
    return 0;
}

static int openLink(const struct v2BleConnect *c) {
    uint8_t own;
    int rc = ble_hs_id_infer_auto(0, &own);
    if (rc) return rc;
    if (ble_gap_disc_active()) ble_gap_disc_cancel();
    target = *c;
    failure = 0;
    serviceStart = serviceEnd = ctrlHandle = ctrlEnd = dataHandle = cccdHandle = 0;
    ble_addr_t peer = {.type = c->addrType};
    memcpy(peer.val, c->addr, 6);
    link = CONNECTING;
    rc = ble_gap_connect(own, &peer, CONNECT_TIMEOUT_MS, NULL, onGap, NULL);
    if (rc) link = IDLE;
    return rc;
}

static void closeLink(void) {
    if (link == CONNECTING) ble_gap_conn_cancel();
    else if (link == CONNECTED) ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
}

// --- the computer's side ------------------------------------------------------------------------

static void refuse(struct v2Reply *reply, uint8_t code) {
    reply->type = V2_NAK;
    reply->len = 1;
    reply->data[0] = code;
}

static bool start(void);

bool bleRequest(uint8_t type, const uint8_t *payload, size_t len, struct v2Reply *reply) {
    switch (type) {
        case V2_BLE_SCAN: {
            const struct v2BleScan *s = (const struct v2BleScan *) payload;
            if (len < sizeof(*s)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
            } else if (s->on && (s->intervalMs < 10 || s->intervalMs > 10000 || !s->windowMs || s->windowMs > s->intervalMs)) {
                refuse(reply, V2_NAK_INVALID_PARAM);
            } else if (s->on && !start()) {
                refuse(reply, stack == FAILED ? V2_NAK_INVALID_PARAM : V2_NAK_BUSY);
            } else {
                if (ready && ble_gap_disc_active()) ble_gap_disc_cancel();  // blePoll() starts it with the new times
                scanConfig = *s;
                scanning = s->on;
            }
            return true;
        }
        case V2_BLE_CONNECT:
            if (len < sizeof(struct v2BleConnect)) refuse(reply, V2_NAK_BAD_LENGTH);
            else if (!ready || link != IDLE) refuse(reply, V2_NAK_BUSY);
            else if (openLink((const struct v2BleConnect *) payload)) refuse(reply, V2_NAK_INVALID_PARAM);
            return true;
        case V2_BLE_WRITE: {
            const struct v2BleWrite *w = (const struct v2BleWrite *) payload;
            if (len <= sizeof(*w)) {
                refuse(reply, V2_NAK_BAD_LENGTH);
                return true;
            }
            const uint16_t handle = w->flags & V2_BLE_TO_DATA ? dataHandle : ctrlHandle;
            if (!usable || !handle) {
                refuse(reply, V2_NAK_INVALID_PARAM);
                return true;
            }
            const size_t n = len - sizeof(*w);
            const int rc = w->flags & V2_BLE_CONFIRM ? ble_gattc_write_flat(conn, handle, w->bytes, n, onWritten, NULL)
                                                     : ble_gattc_write_no_rsp_flat(conn, handle, w->bytes, n);
            if (rc) refuse(reply, V2_NAK_BUSY);
            return true;
        }
        case V2_BLE_DISCONNECT:
            closeLink();
            return true;
        default:
            return false;
    }
}

void blePoll(bool linked) {
    if (stack != STARTED) return;
    if (!linked) {  // nobody is listening
        scanning = false;
        if (ready && ble_gap_disc_active()) ble_gap_disc_cancel();
        closeLink();
        xQueueReset(events);
        memset(seen, 0, sizeof(seen));
        return;
    }
    if (scanning && link == IDLE) startScan();
    struct bleEvent e;
    while (v2EventsQueued() < 12 && xQueueReceive(events, &e, 0) == pdTRUE) v2QueueEvent(e.type, e.data, e.len, false);
}

static void onSync(void) {
    if (ble_hs_util_ensure_addr(0) == 0) ready = true;
}

static void onReset(int reason) {
    ESP_LOGW(TAG, "the Bluetooth stack restarts: %d", reason);
    ready = false;
}

static void hostTask(void *arg) {
    nimble_port_run();
    nimble_port_freertos_deinit();
}

// Takes the memory from the picture cache; those blocks are asked for again
static bool start(void) {
    if (stack != NOT_STARTED) return stack == STARTED;
    if (!cacheRelease(HEAP_NEEDED)) return false;  // a block is being sent, so not just now
    stack = FAILED;
    events = xQueueCreate(EVENTS, sizeof(struct bleEvent));
    if (!events) return false;
    // The radio's calibration is kept there. Without it Bluetooth still works, it only starts slower.
    if (nvs_flash_init() != ESP_OK) ESP_LOGW(TAG, "no stored calibration");
    if (nimble_port_init() != ESP_OK) {
        ESP_LOGE(TAG, "Bluetooth did not start");
        return false;
    }
    ble_hs_cfg.sync_cb = onSync;
    ble_hs_cfg.reset_cb = onReset;
    ble_att_set_preferred_mtu(MTU);
    nimble_port_freertos_init(hostTask);
    stack = STARTED;
    return true;
}
