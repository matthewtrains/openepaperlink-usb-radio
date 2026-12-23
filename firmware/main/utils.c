#include "utils.h"

#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

void delay(int ms) { vTaskDelay(pdMS_TO_TICKS(ms)); }

uint32_t getMillis(void) { return (uint32_t) (esp_timer_get_time() / 1000); }
