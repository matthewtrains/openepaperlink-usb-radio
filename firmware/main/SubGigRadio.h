#ifndef _SUBGIG_RADIO_H_
#define _SUBGIG_RADIO_H_

//sub-GHz 866 Mhz channels start at 100
#define FIRST_866_CHAN              (100)
#define NUM_866_CHANNELS            (6)

//sub-GHz 915 Mhz channels start at 200
#define FIRST_915_CHAN              (200)
#define NUM_915_CHANNELS            (6)

typedef enum {
   SUBGIG_ERR_NONE,
   SUBGIG_CC1101_NOT_FOUND,
   SUBGIG_NOT_INITIALIZED,
   SUBGIG_NOT_ENABLED,
   SUBGIG_TX_FAILED,
   SUBGIG_TX_BAD_LEN,
   SUBGIG_INVALID_CHANNEL,
} SubGigErr;

// Datenrate des SubGHz-Funks. Beide Betriebsarten unterscheiden sich nur in
// Symbol rate and deviation; the channel spacing stays the same.
#define SUBGIG_SPEED_250K           (0)
#define SUBGIG_SPEED_38K            (1)

typedef struct {
   uint8_t Speed;        // SUBGIG_SPEED_*
   uint8_t Present:1;
   uint8_t Enabled:1;
   uint8_t FreqTest:1;
   uint8_t RxAvailable:1;
   uint8_t Initialized:1;
   uint8_t FixedRegsSet:1;
} SubGigData;

extern SubGigData gSubGigData;

// Result of the wiring check at startup
#define SUBGIG_WIRE_MISO   0x01  // the module answers its select line (CSN, MISO, power)
#define SUBGIG_WIRE_CHIP   0x02  // it identifies itself as a CC1101 (SCK, MOSI)
#define SUBGIG_WIRE_GDO0   0x04
#define SUBGIG_WIRE_GDO2   0x08
extern uint8_t gSubGigWiring;
extern uint8_t gSubGigChipVersion;

SubGigErr SubGig_radio_init(uint8_t ch);
SubGigErr SubGig_radioTx(uint8_t *packet);
SubGigErr SubGig_radioSetChannel(uint8_t ch);
SubGigErr SubGig_radioSetSpeed(uint8_t Speed);
uint8_t SubGig_radioGetSpeed(void);
int8_t SubGig_commsRxUnencrypted(uint8_t *data);
SubGigErr SubGig_FreqTest(bool b866Mhz,bool bStart);

#endif   // _SUBGIG_RADIO_H_

