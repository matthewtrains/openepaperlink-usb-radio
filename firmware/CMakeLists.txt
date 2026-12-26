cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# Only the ESP-IDF parts this firmware uses
idf_build_set_property(MINIMAL_BUILD ON)
# The firmware's version, and the kind of board it is for: an update has to be for the same one (main/update.c).
# Raise the number for every published change. 38: optional screen. 39: only an ESP32-C6 build. 40: the setting for
# new tags works. 41: updates over the cable. 44: the hub's touchscreen
set(number 44)
if("${SDKCONFIG_DEFAULTS}" MATCHES "sc01")
    set(PROJECT_VER "${number}-sc01")
elseif("${SDKCONFIG_DEFAULTS}" MATCHES "uart")
    set(PROJECT_VER "${number}-uart")
elseif("${SDKCONFIG_DEFAULTS}" MATCHES "c6")
    set(PROJECT_VER "${number}-c6")
else()
    set(PROJECT_VER "${number}-usb")
endif()
project(oepl_usb_radio)
