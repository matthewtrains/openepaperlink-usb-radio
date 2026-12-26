// S3 <-> radio protocol v2: message definitions and framing, shared by the ESP32 AP firmware
// (ESP32_AP-Flasher) and the ESP32-C6/H2 radio firmware (ARM_Tag_FW/OpenEPaperLink_esp32_C6_AP).
//
// On the wire every frame is COBS(header | payload | crc16) followed by 0x00. All integers
// little-endian, all structs packed, MACs in over-the-air byte order (as in oepl-proto.h).
// The payload length follows from the frame; variable-length payloads end with a flexible array.
//
// Startup: the S3 talks the old ASCII protocol at 115200 baud first (RDY?, NFO?). A v2 radio adds
// CAP>xxxx to its NFO? answer; the S3 then sends FRM1, both wait 20 ms after the radio's ACK> and
// continue at 2 Mbaud with frames, starting with HELLO.
//
// Every frame that is not a response gets exactly one response (ACK, NAK, HELLO_REPLY or STATUS)
// with the same seq. The sender resends an unanswered frame after V2_ACK_TIMEOUT_MS with the same
// seq and V2_FLAG_RETRANSMIT, at most V2_RETRIES times. The receiver handles a seq only once and
// answers a repeated one with the response it sent before.

#pragma once

#include <stddef.h>
#include <stdint.h>

#define V2_PROTO_MAJOR 2
#define V2_PROTO_MINOR 1

#define V2_BAUD 2000000
#define V2_MAX_PAYLOAD 256  // bytes after the header, before the CRC
#define V2_MAX_FRAME_RAW (3 + V2_MAX_PAYLOAD + 2)
#define V2_MAX_FRAME_COBS (V2_MAX_FRAME_RAW + V2_MAX_FRAME_RAW / 254 + 1)
#define V2_CHUNK_MAX 240     // data bytes in one DATA_CHUNK
#define V2_BLOCK_SIZE 4096   // the tag's request unit
#define V2_ACK_TIMEOUT_MS 30
#define V2_RETRIES 3
#define V2_CHUNK_WINDOW 4
#define V2_HEARTBEAT_MS 1000
#define V2_SWITCH_DELAY_MS 20  // after the ACK> to FRM1, before both sides change baud rate

// --- frame header -------------------------------------------------------------------------------

#define V2_FLAG_RESPONSE 0x01    // ACK, NAK, HELLO_REPLY, STATUS
#define V2_FLAG_RETRANSMIT 0x02  // diagnostics only

struct v2Header {
    uint8_t type;
    uint8_t seq;  // per direction; a response carries the seq of what it answers
    uint8_t flags;
} __attribute__((packed));

// --- message types ------------------------------------------------------------------------------

enum v2Type {  // values for v2Header.type
    // S3 -> radio
    V2_HELLO = 0x01,
    V2_HEARTBEAT = 0x02,
    V2_SET_CONFIG = 0x03,
    V2_SET_PENDING = 0x04,
    V2_CANCEL_PENDING = 0x05,
    V2_DATA_CHUNK = 0x06,
    V2_DATA_DROP = 0x07,
    V2_GET_STATS = 0x08,
    V2_ALLOW_CLEAR = 0x09,
    V2_ALLOW_ADD = 0x0A,
    V2_ALLOW_REMOVE = 0x0B,
    // only the USB radio, see V2_CAP_SCREEN
    V2_SCREEN_DATA = 0x20,
    V2_SCREEN_SHOW = 0x21,
    V2_SCREEN_READ = 0x22,
    // only the USB radio, see V2_CAP_HUB
    V2_HUB_INFO = 0x24,
    V2_HUB_DATA = 0x25,
    V2_HUB_DRAW = 0x26,
    V2_HUB_SET = 0x27,
    V2_HUB_BEEP = 0x28,
    V2_HUB_STATS = 0x29,  // see V2_CAP_HUB_STATS
    // only the USB radio, see V2_CAP_BLE
    V2_BLE_SCAN = 0x30,
    V2_BLE_CONNECT = 0x31,
    V2_BLE_WRITE = 0x32,
    V2_BLE_DISCONNECT = 0x33,
    // only the USB radio, see V2_CAP_UPDATE
    V2_FW_INFO = 0x38,
    V2_FW_BEGIN = 0x39,
    V2_FW_DATA = 0x3A,
    V2_FW_END = 0x3B,
    V2_FW_KEEP = 0x3C,
    // radio -> S3, events
    V2_CHECKIN = 0x40,
    V2_DATA_NEEDED = 0x41,
    V2_BLOCK_SERVED = 0x42,
    V2_XFER_COMPLETE = 0x43,
    V2_XFER_TIMEOUT = 0x44,
    V2_TAG_RETURN_DATA = 0x45,
    V2_LOG = 0x46,
    V2_HUB_TOUCH = 0x48,
    V2_BLE_ADV = 0x50,
    V2_BLE_STATE = 0x51,
    V2_BLE_NOTIFY = 0x52,
    V2_BLE_WRITTEN = 0x53,
    // responses, both directions
    V2_ACK = 0x7E,
    V2_NAK = 0x7F,
    // radio -> S3, typed replies
    V2_HELLO_REPLY = 0x81,
    V2_STATUS = 0x82,
};

enum v2NakCode {  // values for v2Nak.code
    V2_NAK_UNKNOWN_TYPE = 1,
    V2_NAK_BAD_LENGTH = 2,
    V2_NAK_INVALID_PARAM = 3,
    V2_NAK_NO_SLOT = 4,
    V2_NAK_NO_CACHE_SPACE = 5,
    V2_NAK_BUSY = 6,
};

// capability bits: caps in HELLO_REPLY, wantedCaps in HELLO, CAP> in the ASCII NFO? answer
#define V2_CAP_FRAMING (1 << 0)
#define V2_CAP_BLOCK_CACHE (1 << 1)
#define V2_CAP_SUBGHZ (1 << 2)
#define V2_CAP_TAG_RETURN_DATA (1 << 3)
#define V2_CAP_RESERVED_BAUD (1 << 4)  // reserved: 2 Mbaud only
#define V2_CAP_LOG (1 << 5)
#define V2_CAP_ALLOW_LIST (1 << 6)  // ALLOW_* and the lock bits in SET_CONFIG

#define V2_CAP_SCREEN (1 << 7)      // SCREEN_*. Set with or without a screen connected
#define V2_CAP_24GHZ (1 << 8)       // only the USB radio: it answers tags on 802.15.4
#define V2_CAP_BLE (1 << 9)         // BLE_*
#define V2_CAP_UPDATE (1 << 10)     // FW_*: new firmware over the cable
#define V2_CAP_HUB (1 << 11)        // HUB_*. Set with or without the touchscreen connected
#define V2_CAP_HUB_HOLD (1 << 12)   // V2_HUB_HOLD
#define V2_CAP_HUB_STATS (1 << 13)  // HUB_STATS

#define V2_RADIO_24GHZ 0
#define V2_RADIO_SUBGHZ 1

// --- S3 -> radio --------------------------------------------------------------------------------

struct v2Hello {
    uint8_t protoMajor;
    uint8_t protoMinor;
    uint16_t wantedCaps;
} __attribute__((packed));

// FW_BEGIN, then FW_DATA in order, then FW_END: checks it, and the radio restarts with it. It is on trial then and
// goes back to the old one unless FW_KEEP arrives. FW_INFO, FW_END and FW_KEEP have no payload. Answered with ACK,
// for FW_INFO with v2FwInfo in it. Send the next one only after the answer: writing flash stops everything else.
struct v2FwInfo {
    uint8_t onTrial;
    char    version[32];  // "41-usb": number and kind of board
} __attribute__((packed));

struct v2FwBegin {
    uint32_t size;
} __attribute__((packed));

struct v2FwData {
    uint32_t offset;
    uint8_t  bytes[];
} __attribute__((packed));

// HEARTBEAT and GET_STATS have no payload; both are answered with STATUS.

#define V2_CFG_UNCHANGED_U8 0xFF
#define V2_CFG_UNCHANGED_POWER 0x7F
#define V2_CFG_LOG_FRAMES 0x01
// Bits 1-2: the tag inventory lock (the AP's "Lock tag inventory" setting). Locked, the radio answers
// only the tags on its allow-list (ALLOW_*); learning, also a full check-in of a tag that just booted.
// Frames from other tags get no reply and no event.
#define V2_CFG_LOCK_MASK 0x06
#define V2_CFG_LOCK_SHIFT 1
#define V2_LOCK_OFF 0
#define V2_LOCK_LOCKED 1
#define V2_LOCK_LEARNING 2

#define V2_SUBGHZ_SPEED_250K 0
#define V2_SUBGHZ_SPEED_38K 1
struct v2SetConfig {
    uint8_t channel;        // 11..26 (802.15.4); 0xFF = do not change
    uint8_t subghzChannel;  // 0xFF = do not change
    int8_t txPowerDbm;      // 0x7F = do not change
    uint8_t flags;          // V2_CFG_LOG_FRAMES, V2_CFG_LOCK_MASK
    uint8_t ledBrightness;  // activity LED: 0 = off, 255 = full
    uint8_t subghzSpeed;    // V2_SUBGHZ_SPEED_*; 0xFF = do not change
} __attribute__((packed));

#define V2_SET_CONFIG_MIN_LEN 5

#define V2_PENDING_DATA_FOLLOWS 0x01  // the S3 sends the data as DATA_CHUNKs right away

// One entry per tag MAC: SET_PENDING for a MAC that has one replaces it.
struct v2SetPending {
    uint8_t mac[8];
    uint64_t dataVer;
    uint32_t dataSize;
    uint8_t dataType;
    uint8_t dataTypeArg;
    uint16_t nextCheckin;  // as AvailDataInfo.nextCheckIn: minutes, bit 15 = seconds
    uint16_t ttlMin;       // minutes until the radio drops the entry and reports XFER_TIMEOUT
    uint8_t flags;         // V2_PENDING_DATA_FOLLOWS
} __attribute__((packed));

struct v2CancelPending {
    uint8_t mac[8];  // removes every entry for this MAC; no XFER_TIMEOUT
} __attribute__((packed));

struct v2DataChunk {
    uint64_t dataVer;
    uint32_t offset;     // within the file; a chunk never crosses a 4 KB block boundary
    uint32_t totalSize;  // file size, so the radio knows the size of the last block
    uint8_t bytes[];     // 1..V2_CHUNK_MAX
} __attribute__((packed));

struct v2DataDrop {
    uint64_t dataVer;  // remove all cached blocks of this data
} __attribute__((packed));

// ALLOW_CLEAR has no payload. ALLOW_ADD and ALLOW_REMOVE carry 1..V2_ALLOW_MAX_MACS MACs of 8 bytes.
// Adding a MAC that is on the list, or removing one that is not, is no error. When the list is full,
// ALLOW_ADD adds what fits and is answered with NAK NO_SLOT.
#define V2_ALLOW_MAX_MACS (V2_CHUNK_MAX / 8)

// The picture for the radio's own screen: 1024 bytes, 8 rows of 128 columns, bit 0 at the top. It goes
// in parts with SCREEN_DATA and appears whole with SCREEN_SHOW. Leave its last row and column empty (as
// seen by the user), since the radio moves it by a pixel now and then.
struct v2ScreenData {
    uint16_t offset;
    uint8_t bytes[];  // 1..V2_CHUNK_MAX
} __attribute__((packed));

#define V2_SCREEN_ROTATION_MASK 0x03  // for the pictures that the radio draws without a computer
#define V2_SCREEN_HORIZONTAL 0
#define V2_SCREEN_HORIZONTAL_FLIPPED 1
#define V2_SCREEN_VERTICAL 2  // the top is at the end of the antenna
#define V2_SCREEN_VERTICAL_FLIPPED 3
#define V2_SCREEN_ON 0x04

// Answered with ACK and struct v2ScreenInfo. Without a payload it only asks.
struct v2ScreenShow {
    uint8_t flags;
    uint8_t contrast;
} __attribute__((packed));

struct v2ScreenInfo {
    uint8_t address;  // on I2C; 0 = no screen found
} __attribute__((packed));

// Answered with ACK and V2_SCREEN_READ_LEN bytes of what the screen shows. For tests.
#define V2_SCREEN_READ_LEN 32
struct v2ScreenRead {
    uint16_t offset;
} __attribute__((packed));

// The color touchscreen of the hub (hub.c): 480 x 320 pixels of 2 bytes, RGB565, the high byte first. The
// computer packs an area with zlib, sends it in parts with HUB_DATA and draws it with HUB_DRAW. While the area
// before is still being drawn, HUB_DRAW is answered with NAK BUSY: ask again, what HUB_DATA brought stays.
#define V2_HUB_WIDTH 480
#define V2_HUB_HEIGHT 320
#define V2_HUB_BAND_BYTES (V2_HUB_WIDTH * 16 * 2)  // the largest area, unpacked
#define V2_HUB_PACKED_MAX 8192

#define V2_HUB_NO_LUX 0xFFFF
#define V2_HUB_NO_TEMPERATURE INT16_MIN

// Answered with ACK and this
struct v2HubInfo {
    uint8_t present;      // the touchscreen answers
    uint8_t epoch;        // a new number means that the screen has lost what the computer drew
    uint16_t lux;         // V2_HUB_NO_LUX without a sensor
    int16_t temperature;  // in 0.01 degrees Celsius; V2_HUB_NO_TEMPERATURE without a sensor
    uint8_t humidity;     // in percent
    uint8_t bad;          // areas that could not be unpacked, and
    uint8_t areas;        // all of them, both since the start and starting over at 0
    uint16_t crc;         // CRC-16 of the last area, unpacked. For tests
} __attribute__((packed));

struct v2HubData {
    uint16_t offset;
    uint8_t bytes[];  // 1..V2_CHUNK_MAX
} __attribute__((packed));

struct v2HubDraw {
    uint16_t x, y, w, h;
    uint16_t packed;  // bytes that came with HUB_DATA, and V2_HUB_HOLD
} __attribute__((packed));

#define V2_HUB_HOLD 0x8000  // more areas follow: show them all together, with the last one

#define V2_HUB_FLIP 0x01   // upside down
#define V2_HUB_PULSE 0x02  // the light bar gets brighter and darker
#define V2_HUB_NO_RADIO 0x04  // draw although the CC1101 is missing, to try the screen on its own

struct v2HubSet {
    uint8_t flags;
    uint8_t backlight;         // 0 = off; touches are still reported
    uint8_t red, green, blue;  // of the light bar
} __attribute__((packed));

// HUB_BEEP carries 0..V2_HUB_NOTES of these. New ones end those before
#define V2_HUB_NOTES 16
struct v2HubNote {
    uint16_t hz;  // 0 = a pause
    uint16_t ms;
} __attribute__((packed));

// HUB_STATS is answered with ACK and this: how full and how busy the radio is. Sizes in bytes
struct v2HubStats {
    uint32_t us;           // since the start, starting over at 0 like the next two
    uint32_t idleUs[2];    // of it, how long each core had nothing to do
    uint32_t ram, ramFree, ramLowest;  // inside the chip; the lowest that was ever free
    uint32_t extra, extraFree;         // PSRAM; 0 without it
    uint16_t picturesKb, picturesUsedKb;  // the part of the RAM set aside for tag pictures
    uint16_t mainStack, hubStack;  // that was never used
} __attribute__((packed));

// Event
#define V2_HUB_UP 0
#define V2_HUB_DOWN 1
struct v2HubTouch {
    uint8_t kind;
    uint16_t x, y;
} __attribute__((packed));

// Bluetooth: the radio only carries bytes, the computer knows the tags. One connection at a time; the
// scan pauses while there is one. Addresses are least significant byte first.
struct v2BleScan {
    uint8_t on;
    uint16_t intervalMs;
    uint16_t windowMs;  // listens this long in every interval
} __attribute__((packed));

// Connects, agrees on a packet size, finds the characteristics and subscribes to ctrl. BLE_STATE tells
// how it went.
struct v2BleConnect {
    uint8_t addr[6];
    uint8_t addrType;
    uint16_t service;  // 16-bit UUIDs
    uint16_t ctrl;
    uint16_t data;     // 0: the tag has none
} __attribute__((packed));

#define V2_BLE_TO_DATA 0x01  // to data instead of ctrl
#define V2_BLE_CONFIRM 0x02  // the tag has to confirm it; BLE_WRITTEN follows
struct v2BleWrite {
    uint8_t flags;
    uint8_t bytes[];
} __attribute__((packed));

// BLE_DISCONNECT has no payload. BLE_STATE follows if there was a connection.

// --- radio -> S3 --------------------------------------------------------------------------------

struct v2HelloReply {
    uint8_t protoMajor;
    uint8_t protoMinor;
    uint16_t fwVersion;
    uint8_t hwType;  // as TYP> in the ASCII protocol (0xC6 for the C6 and H2)
    uint8_t mac[8];
    uint16_t caps;
    uint16_t maxPayload;    // V2_MAX_PAYLOAD or smaller
    uint16_t cacheKb;       // 0 = no block cache
    uint16_t pendingSlots;  // size of the pending table
} __attribute__((packed));

#define V2_NO_SUBGHZ_CHANNEL 0xFF

struct v2Status {
    uint32_t uptimeMs;
    uint8_t channel;
    uint8_t subghzChannel;  // V2_NO_SUBGHZ_CHANNEL without a sub-GHz radio
    int8_t txPowerDbm;
    uint8_t lastResetReason;  // esp_reset_reason_t on the C6/H2
    uint16_t pending;         // entries with data
    uint16_t pendingIdle;     // entries without data, idle requests
    uint16_t cacheUsedKb;
    uint32_t rxFrames;  // radio frames received
    uint32_t txFrames;  // radio frames sent
    uint16_t lateRequestsSkipped;  // tag requests too old to answer, since the last STATUS
    uint16_t serialCrcErrors;
    uint16_t serialOverflows;
    uint16_t retransmits;
    uint8_t eventsQueued;
} __attribute__((packed));

#define V2_CHECKIN_FULL 0
#define V2_CHECKIN_SHORT 1

// One per check-in the radio answered. adr is the tag's AvailDataReq as received (zero for a short
// request); answered* is what the radio offered (dataType 0 when it had nothing).
struct v2Checkin {
    uint8_t mac[8];
    uint32_t timestampUs;  // radio time of the request's start of frame
    int8_t rssi;           // as measured by the radio
    uint8_t lqi;
    uint8_t radio;  // V2_RADIO_*
    uint8_t channel;
    uint16_t pan;
    uint8_t kind;  // V2_CHECKIN_*
    uint64_t answeredVer;
    uint8_t answeredType;
    uint8_t adr[21];  // struct AvailDataReq
} __attribute__((packed));

// The radio has no complete block for a block request. pleaseWaitMs is what it told the tag; the S3
// answers with DATA_CHUNKs for [offset, offset + length).
struct v2DataNeeded {
    uint8_t mac[8];
    uint64_t dataVer;
    uint32_t offset;  // blockId * V2_BLOCK_SIZE
    uint32_t length;  // up to V2_BLOCK_SIZE, less for the last block
    uint16_t pleaseWaitMs;
} __attribute__((packed));

// Statistics, one per block burst.
struct v2BlockServed {
    uint8_t mac[8];
    uint64_t dataVer;
    uint8_t blockId;
    uint8_t partsRequested;
    uint8_t framesSent;
    int16_t lateMs;  // burst start minus the promised time
} __attribute__((packed));

struct v2XferEnd {  // XFER_COMPLETE (once per transfer) and XFER_TIMEOUT
    uint8_t mac[8];
    uint64_t dataVer;
} __attribute__((packed));

struct v2TagReturnData {
    uint8_t mac[8];
    uint32_t timestampUs;
    int8_t rssi;
    uint8_t lqi;
    uint8_t data[];  // the tag's tagReturnData as received
} __attribute__((packed));

struct v2Log {
    uint8_t level;  // as esp_log_level_t
    char text[];    // not terminated
} __attribute__((packed));

// The manufacturer data of an advertisement, for these companies only and at most every 15 s for a tag
#define V2_BLE_COMPANY_OEPL 0x1337
#define V2_BLE_COMPANY_GICISKY 0x5053
#define V2_BLE_ADV_MAX 31
struct v2BleAdv {
    uint8_t addr[6];
    uint8_t addrType;
    int8_t rssi;
    uint8_t data[];  // starts with the company
} __attribute__((packed));

#define V2_BLE_CLOSED 0
#define V2_BLE_READY 1
struct v2BleState {
    uint8_t state;
    int16_t reason;  // NimBLE's code: why it was closed or did not open
    uint16_t mtu;    // a write holds 3 bytes less
} __attribute__((packed));

// BLE_NOTIFY has what the tag sent on ctrl, up to this many bytes
#define V2_BLE_NOTIFY_MAX 64

struct v2BleWritten {
    int16_t status;  // 0: the tag confirmed it
} __attribute__((packed));

struct v2Nak {
    uint8_t code;  // v2NakCode
} __attribute__((packed));

// --- size checks --------------------------------------------------------------------------------

#ifdef __cplusplus
#define V2_STATIC_ASSERT static_assert
#else
#define V2_STATIC_ASSERT _Static_assert
#endif

V2_STATIC_ASSERT(sizeof(struct v2Header) == 3, "header");
V2_STATIC_ASSERT(sizeof(struct v2Hello) == 4, "HELLO");
V2_STATIC_ASSERT(sizeof(struct v2SetConfig) == 6, "SET_CONFIG");
V2_STATIC_ASSERT(sizeof(struct v2SetPending) == 27, "SET_PENDING");
V2_STATIC_ASSERT(sizeof(struct v2CancelPending) == 8, "CANCEL_PENDING");
V2_STATIC_ASSERT(sizeof(struct v2DataChunk) + V2_CHUNK_MAX <= V2_MAX_PAYLOAD, "DATA_CHUNK");
V2_STATIC_ASSERT(sizeof(struct v2DataChunk) == 16, "DATA_CHUNK header");
V2_STATIC_ASSERT(sizeof(struct v2DataDrop) == 8, "DATA_DROP");
V2_STATIC_ASSERT(sizeof(struct v2HelloReply) == 21, "HELLO_REPLY");
V2_STATIC_ASSERT(sizeof(struct v2Status) == 31, "STATUS");
V2_STATIC_ASSERT(sizeof(struct v2Checkin) == 49, "CHECKIN");
V2_STATIC_ASSERT(sizeof(struct v2DataNeeded) == 26, "DATA_NEEDED");
V2_STATIC_ASSERT(sizeof(struct v2BlockServed) == 21, "BLOCK_SERVED");
V2_STATIC_ASSERT(sizeof(struct v2XferEnd) == 16, "XFER_COMPLETE / XFER_TIMEOUT");
V2_STATIC_ASSERT(sizeof(struct v2BleScan) == 5, "BLE_SCAN");
V2_STATIC_ASSERT(sizeof(struct v2BleConnect) == 13, "BLE_CONNECT");
V2_STATIC_ASSERT(sizeof(struct v2BleAdv) == 8, "BLE_ADV");
V2_STATIC_ASSERT(sizeof(struct v2BleState) == 5, "BLE_STATE");
V2_STATIC_ASSERT(sizeof(struct v2TagReturnData) + 101 <= V2_MAX_PAYLOAD, "TAG_RETURN_DATA");

// --- framing ------------------------------------------------------------------------------------

// CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final xor
static inline uint16_t v2Crc16(const uint8_t* data, size_t len) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (uint8_t b = 0; b < 8; b++) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
    return crc;
}

// COBS-encodes len bytes from src into dst (room for len + len / 254 + 1 bytes); returns the encoded
// length. The 0x00 delimiter is not included.
static inline size_t v2CobsEncode(const uint8_t* src, size_t len, uint8_t* dst) {
    size_t out = 1, codePos = 0;
    uint8_t code = 1;
    for (size_t i = 0; i < len; i++) {
        if (src[i] == 0) {
            dst[codePos] = code;
            codePos = out++;
            code = 1;
        } else {
            dst[out++] = src[i];
            if (++code == 0xFF) {
                dst[codePos] = code;
                codePos = out++;
                code = 1;
            }
        }
    }
    dst[codePos] = code;
    return out;
}

// Decodes a COBS frame (without its 0x00 delimiter) into dst; returns the decoded length, or -1 if
// the frame is malformed or does not fit in dstMax.
static inline int v2CobsDecode(const uint8_t* src, size_t len, uint8_t* dst, size_t dstMax) {
    size_t in = 0, out = 0;
    while (in < len) {
        const uint8_t code = src[in++];
        if (code == 0) return -1;
        for (uint8_t i = 1; i < code; i++) {
            if (in >= len || out >= dstMax || src[in] == 0) return -1;
            dst[out++] = src[in++];
        }
        if (code != 0xFF && in < len) {
            if (out >= dstMax) return -1;
            dst[out++] = 0;
        }
    }
    return (int)out;
}

// Builds a complete wire frame (COBS + 0x00) in wire (room for V2_MAX_FRAME_COBS + 1 bytes);
// returns its length, or 0 if the payload is too long.
static inline size_t v2BuildFrame(uint8_t type, uint8_t seq, uint8_t flags, const void* payload, size_t len, uint8_t* wire) {
    uint8_t raw[V2_MAX_FRAME_RAW];
    if (len > V2_MAX_PAYLOAD) return 0;
    raw[0] = type;
    raw[1] = seq;
    raw[2] = flags;
    for (size_t i = 0; i < len; i++) raw[3 + i] = ((const uint8_t*)payload)[i];
    const uint16_t crc = v2Crc16(raw, 3 + len);
    raw[3 + len] = (uint8_t)(crc & 0xFF);
    raw[4 + len] = (uint8_t)(crc >> 8);
    const size_t n = v2CobsEncode(raw, len + 5, wire);
    wire[n] = 0x00;
    return n + 1;
}

// Checks a decoded frame (header | payload | crc16); true if the CRC matches. The payload length
// is rawLen - 5.
static inline int v2CheckFrame(const uint8_t* raw, int rawLen) {
    if (rawLen < 5) return 0;
    const uint16_t crc = v2Crc16(raw, (size_t)rawLen - 2);
    return raw[rawLen - 2] == (uint8_t)(crc & 0xFF) && raw[rawLen - 1] == (uint8_t)(crc >> 8);
}
