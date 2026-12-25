idf_component_register(SRCS "utils.c" "second_uart.c" "radio.c" "SubGigRadio.c" "cc1101_radio.c"
                            "main.c" "v2link.c" "blockcache.c" "screen.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_driver_gpio esp_driver_spi esp_driver_uart
                                     esp_driver_usb_serial_jtag esp_timer esp_driver_i2c nvs_flash)
