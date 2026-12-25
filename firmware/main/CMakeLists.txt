set(srcs "utils.c" "second_uart.c" "main.c" "v2link.c" "blockcache.c")
set(requires esp_driver_uart esp_driver_usb_serial_jtag esp_timer nvs_flash)
if(IDF_TARGET STREQUAL "esp32c6")  # 2.4 GHz and Bluetooth tags
    list(APPEND srcs "radio24.c" "ble.c")
    list(APPEND requires ieee802154 bt)
else()                             # sub-GHz tags, through a CC1101
    list(APPEND srcs "radio.c" "SubGigRadio.c" "cc1101_radio.c" "screen.c")
    list(APPEND requires esp_driver_gpio esp_driver_spi esp_driver_i2c)
endif()
idf_component_register(SRCS ${srcs} INCLUDE_DIRS "." PRIV_REQUIRES ${requires})
