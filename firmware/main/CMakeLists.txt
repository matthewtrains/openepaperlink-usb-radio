set(srcs "utils.c" "second_uart.c" "main.c" "v2link.c" "blockcache.c" "update.c" "ble.c"
         "SubGigRadio.c" "cc1101_radio.c" "screen.c")
set(requires esp_driver_uart esp_driver_usb_serial_jtag esp_timer nvs_flash app_update esp_app_format bt
             esp_driver_gpio esp_driver_spi esp_driver_i2c)
if(IDF_TARGET STREQUAL "esp32c6")  # 2.4 GHz tags too
    list(APPEND srcs "radio24.c")
    list(APPEND requires ieee802154)
else()
    list(APPEND srcs "radio.c" "hub.c")
    list(APPEND requires esp_driver_ledc esp_driver_rmt esp_lcd esp_rom)
endif()
idf_component_register(SRCS ${srcs} INCLUDE_DIRS "." PRIV_REQUIRES ${requires})
